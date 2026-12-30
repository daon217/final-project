// 원본 사진을 브라우저에서 줄여 JPEG로 다시 저장한다.
// 긴 변 1600px, 화질 0.8. 2MB를 넘으면 화질을 낮춘다. 다시 저장하면서 위치 정보(EXIF)도 사라진다.

const MAX_EDGE = 1600
const MAX_BYTES = 2 * 1024 * 1024
const QUALITIES = [0.8, 0.7, 0.6, 0.5]

export class UnreadableImageError extends Error {}
export class TooLargeImageError extends Error {}

// 고르기 전에 확인: 형식은 JPG·PNG·WebP, 원본은 25MB까지(브라우저 메모리 보호)
export const ACCEPTED_TYPES = ['image/jpeg', 'image/png', 'image/webp']
export const MAX_ORIGINAL_BYTES = 25 * 1024 * 1024
export const UPLOAD_LIMIT_BYTES = MAX_BYTES

export async function convertImage(file: File): Promise<Blob> {
  let bitmap: ImageBitmap
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' })
  } catch {
    throw new UnreadableImageError("This file can't be opened.")
  }
  const scale = Math.min(1, MAX_EDGE / Math.max(bitmap.width, bitmap.height))
  const width = Math.round(bitmap.width * scale)
  const height = Math.round(bitmap.height * scale)
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new UnreadableImageError("This file can't be opened.")
  ctx.fillStyle = '#fff' // 투명 PNG가 검게 나오지 않도록
  ctx.fillRect(0, 0, width, height)
  ctx.drawImage(bitmap, 0, 0, width, height)
  bitmap.close()

  let blob: Blob | null = null
  for (const q of QUALITIES) {
    blob = await new Promise<Blob | null>((r) => canvas.toBlob(r, 'image/jpeg', q))
    if (blob && blob.size <= MAX_BYTES) return blob
  }
  if (!blob) throw new UnreadableImageError("This file can't be opened.")
  throw new TooLargeImageError('This photo is too large.') // 가장 낮은 화질로도 2MB를 넘음
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}
