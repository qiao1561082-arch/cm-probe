// 把数据用密码加密，前端用同样的算法解开
import { webcrypto as crypto } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';

const [, , inPath, outPath, password] = process.argv;
if (!inPath || !outPath || !password) {
  console.error('用法: node cmcrypt.mjs <输入.json> <输出.json> <密码>');
  process.exit(2);
}

const enc = new TextEncoder();
const salt = crypto.getRandomValues(new Uint8Array(16));
const iv = crypto.getRandomValues(new Uint8Array(12));

const baseKey = await crypto.subtle.importKey('raw', enc.encode(password), 'PBKDF2', false, ['deriveKey']);
const key = await crypto.subtle.deriveKey(
  { name: 'PBKDF2', salt, iterations: 120000, hash: 'SHA-256' },
  baseKey,
  { name: 'AES-GCM', length: 256 },
  false,
  ['encrypt']
);

const plain = readFileSync(inPath, 'utf8');
const cipher = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, enc.encode(plain));

const b64 = (u8) => Buffer.from(u8).toString('base64');
const out = { v: 1, salt: b64(salt), iv: b64(iv), data: b64(new Uint8Array(cipher)) };
writeFileSync(outPath, JSON.stringify(out));
console.log('加密完成 ->', outPath, '| 密文', out.data.length, '字节');
