'use strict';
/*
 * WorkBuddy 本地凭据解密器（由 WorkBuddy 自带的 Electron 运行时执行，不显示界面）。
 *
 * 客户端把 accessToken 存成「信封」格式（$wbEncrypted + AES-256-GCM），
 * 解钥只存在于客户端进程的原生存储绑定里，所以只能借客户端的运行时来解。
 * 运行时以 ELECTRON_RUN_AS_NODE 模式启动，1 秒内结束，不会弹出窗口。
 *
 * 协议：stdin 收一行 JSON，stdout 回一行 JSON。
 *   {"version":1,"operation":"probe"}                     -> {"version":1,"ok":true,"electron":"x.y.z"}
 *   {"version":1,"operation":"decrypt","value":<信封对象>} -> {"version":1,"ok":true,"accessToken":"..."}
 */
const crypto = require('crypto');

const INPUT_LIMIT = 65536;
const fail = reason => { throw { reason }; };
const isObject = value => value !== null && typeof value === 'object' && !Array.isArray(value);

function base64Bytes(value, expectedLength) {
  if (typeof value !== 'string' || value.length > INPUT_LIMIT) fail('INVALID_FORMAT');
  const bytes = Buffer.from(value, 'base64');
  if (bytes.toString('base64') !== value) fail('INVALID_FORMAT');
  if (expectedLength !== undefined && bytes.length !== expectedLength) fail('INVALID_FORMAT');
  return bytes;
}

function decodeUtf8(bytes) {
  const text = bytes.toString('utf8');
  if (!Buffer.from(text, 'utf8').equals(bytes)) fail('INVALID_FORMAT');
  return text;
}

function parseEnvelope(value) {
  if (!isObject(value) || value.$wbEncrypted !== 1) fail('UNSUPPORTED_ENVELOPE');
  if (Object.keys(value).sort().join(',') !== '$wbEncrypted,envelope') fail('UNSUPPORTED_ENVELOPE');
  let envelope;
  try {
    envelope = JSON.parse(decodeUtf8(base64Bytes(value.envelope)));
  } catch (error) {
    fail((error && error.reason) || 'INVALID_FORMAT');
  }
  if (!isObject(envelope) || envelope.suite !== 1) fail('UNSUPPORTED_ENVELOPE');
  if (Object.keys(envelope).sort().join(',') !== 'authTag,ciphertext,keyId,nonce,suite') fail('INVALID_FORMAT');
  if (typeof envelope.keyId !== 'string' || !/^[0-9a-f]{16}$/.test(envelope.keyId)) fail('INVALID_FORMAT');
  return {
    keyId: envelope.keyId,
    nonce: base64Bytes(envelope.nonce, 12),
    tag: base64Bytes(envelope.authTag, 16),
    ciphertext: base64Bytes(envelope.ciphertext),
  };
}

function nativeStorage() {
  try {
    const storage = process._linkedBinding('electron_browser_workbuddy_storage');
    if (typeof storage.loggerGet !== 'function') fail('RUNTIME_UNAVAILABLE');
    return storage;
  } catch (error) {
    fail('RUNTIME_UNAVAILABLE');
  }
}

function decryptToken(envelope) {
  let payload;
  try {
    payload = JSON.parse(nativeStorage().loggerGet());
  } catch (error) {
    fail('RUNTIME_UNAVAILABLE');
  }
  if (!isObject(payload) || payload.version !== 1) fail('RUNTIME_UNAVAILABLE');

  let secret;
  try {
    secret = base64Bytes(payload.atRestSecretKey, 32);
  } catch (error) {
    fail('RUNTIME_UNAVAILABLE');
  }
  const isEmpty = secret.every(byte => byte === 0);
  secret.fill(0);
  if (isEmpty) fail('RUNTIME_UNAVAILABLE');

  const key = crypto.createHash('sha256').update(payload.atRestSecretKey, 'utf8').digest();
  payload = null;
  if (crypto.createHash('sha256').update(key).digest('hex').slice(0, 16) !== envelope.keyId) {
    fail('KEY_MISMATCH');
  }

  const lengthPrefix = text => {
    const bytes = Buffer.from(text, 'utf8');
    const length = Buffer.alloc(4);
    length.writeUInt32BE(bytes.length);
    return Buffer.concat([length, bytes]);
  };
  const aad = Buffer.concat([
    Buffer.from('WB-AAD\0', 'ascii'),
    Buffer.from([1]),
    lengthPrefix('WBEV1'),
    lengthPrefix('sym-v1'),
    Buffer.from([0, 0, 0, 1]),
    lengthPrefix(envelope.keyId),
    Buffer.from([2, 0, 0]),
  ]);

  let plaintext;
  try {
    const decipher = crypto.createDecipheriv('aes-256-gcm', key, envelope.nonce, { authTagLength: 16 });
    decipher.setAAD(aad);
    decipher.setAuthTag(envelope.tag);
    plaintext = Buffer.concat([decipher.update(envelope.ciphertext), decipher.final()]);
  } catch (error) {
    fail('DECRYPT_FAILED');
  }
  const token = decodeUtf8(plaintext);
  key.fill(0);
  plaintext.fill(0);
  if (!token.length || token.length > 32768) fail('INVALID_FORMAT');
  return token;
}

const chunks = [];
let size = 0;
const reply = value => process.stdout.write(
  JSON.stringify(Object.assign({ version: 1 }, value)),
  () => process.exit(value.ok ? 0 : 1),
);

process.stdin.on('data', chunk => {
  size += chunk.length;
  if (size > INPUT_LIMIT) reply({ ok: false, reason: 'INVALID_FORMAT' });
  else chunks.push(chunk);
});
process.stdin.on('end', () => {
  try {
    const request = JSON.parse(decodeUtf8(Buffer.concat(chunks)));
    if (!isObject(request) || request.version !== 1) fail('HELPER_PROTOCOL');
    if (request.operation === 'probe') {
      nativeStorage();
      reply({ ok: true, electron: process.versions.electron || 'unknown' });
    } else if (request.operation === 'decrypt') {
      reply({ ok: true, accessToken: decryptToken(parseEnvelope(request.value)) });
    } else {
      fail('HELPER_PROTOCOL');
    }
  } catch (error) {
    reply({ ok: false, reason: (error && error.reason) || 'HELPER_PROTOCOL' });
  }
});
