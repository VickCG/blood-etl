import { createHash, randomUUID } from 'node:crypto';
import { constants } from 'node:fs';
import { link, open, readFile, rename, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { Refusal } from './refusal.js';

export function sha256(data: Buffer | string): string {
  return createHash('sha256').update(data).digest('hex');
}

export async function fileDigest(path: string): Promise<string> {
  return sha256(await readFile(path));
}

export async function readBounded(path: string, limit: number): Promise<Buffer> {
  const handle = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const stats = await handle.stat();
    if (!stats.isFile()) throw new Refusal('E_SOURCE_KIND');
    if (stats.size > limit) throw new Refusal('E_LIMIT');

    const content = Buffer.alloc(limit + 1);
    const { bytesRead } = await handle.read(content, 0, content.length, 0);
    if (bytesRead > limit) throw new Refusal('E_LIMIT');
    return content.subarray(0, bytesRead);
  } finally {
    await handle.close();
  }
}

async function syncDirectory(path: string): Promise<void> {
  const handle = await open(path, constants.O_RDONLY);
  try {
    await handle.sync();
  } finally {
    await handle.close();
  }
}

async function writeTemporary(path: string, content: string): Promise<string> {
  const temporary = join(dirname(path), `.tmp-${randomUUID()}`);
  const handle = await open(temporary, 'wx', 0o600);
  try {
    await handle.writeFile(content);
    await handle.sync();
  } finally {
    await handle.close();
  }
  return temporary;
}

export async function replaceFile(path: string, content: string): Promise<void> {
  await rename(await writeTemporary(path, content), path);
  await syncDirectory(dirname(path));
}

function isExistingFile(error: unknown): boolean {
  return error instanceof Error && 'code' in error && error.code === 'EEXIST';
}

export async function createFile(path: string, content: string): Promise<boolean> {
  const temporary = await writeTemporary(path, content);
  try {
    await link(temporary, path);
    await syncDirectory(dirname(path));
    return true;
  } catch (error) {
    if (isExistingFile(error)) return false;
    throw error;
  } finally {
    await rm(temporary, { force: true });
  }
}
