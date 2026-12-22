export interface ApprovedThumbnail {
  video: File;
  jpeg: Blob;
  source: string;
  credit: string;
}

export const thumbnailByteCap = 2 * 1024 * 1024;

export function currentThumbnail(approval: ApprovedThumbnail | undefined, video: File | undefined) {
  return approval && approval.video === video ? approval : undefined;
}

function crc32(bytes: Uint8Array) {
  let crc = 0xffffffff;
  for (const byte of bytes) {
    crc ^= byte;
    for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
  }
  return (crc ^ 0xffffffff) >>> 0;
}

/** ZIP store mode; only two fixed names, no external dependency or MP4 buffering. */
export async function youtubeAssets(notes: string, jpeg: Blob): Promise<Blob> {
  const encoder = new TextEncoder();
  const text = encoder.encode(notes);
  if (text.length > 64 * 1024 || jpeg.type !== 'image/jpeg' || jpeg.size < 4 || jpeg.size >= thumbnailByteCap) {
    throw new Error('The post notes or thumbnail exceed the download limits.');
  }
  const image = new Uint8Array(await jpeg.arrayBuffer());
  if (image[0] !== 0xff || image[1] !== 0xd8 || image[image.length - 2] !== 0xff || image[image.length - 1] !== 0xd9) {
    throw new Error('The approved thumbnail could not be read.');
  }
  const items = [
    { name: encoder.encode('post-notes.txt'), data: text },
    { name: encoder.encode('thumbnail.jpg'), data: image },
  ];
  const localSize = items.reduce((sum, entry) => sum + 30 + entry.name.length + entry.data.length, 0);
  const centralSize = items.reduce((sum, entry) => sum + 46 + entry.name.length, 0);
  const bytes = new Uint8Array(localSize + centralSize + 22);
  const view = new DataView(bytes.buffer);
  const u16 = (at: number, value: number) => view.setUint16(at, value, true);
  const u32 = (at: number, value: number) => view.setUint32(at, value, true);
  let head = 0;
  let central = localSize;
  for (const {name, data} of items) {
    const crc = crc32(data);
    u32(head, 0x04034b50); u16(head + 4, 20); u16(head + 12, 33);
    u32(head + 14, crc); u32(head + 18, data.length); u32(head + 22, data.length); u16(head + 26, name.length);
    bytes.set(name, head + 30); bytes.set(data, head + 30 + name.length);
    u32(central, 0x02014b50); u16(central + 4, 20); u16(central + 6, 20); u16(central + 14, 33);
    u32(central + 16, crc); u32(central + 20, data.length); u32(central + 24, data.length); u16(central + 28, name.length);
    u32(central + 42, head); bytes.set(name, central + 46);
    head += 30 + name.length + data.length; central += 46 + name.length;
  }
  u32(central, 0x06054b50); u16(central + 8, items.length); u16(central + 10, items.length);
  u32(central + 12, centralSize); u32(central + 16, localSize);
  return new Blob([bytes], {type:'application/zip'});
}
