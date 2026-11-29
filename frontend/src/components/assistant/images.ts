export const IMAGE_ACCEPT = '.png,.jpg,.jpeg,.webp,.gif,image/png,image/jpeg,image/webp,image/gif';
const MAX_FILES = 4;
const MAX_SIZE = 4_000_000;
const MAX_TOTAL_SIZE = 8_000_000;

export type ChatImage = { name: string; size: number; url: string };

function readImage(file: File): Promise<ChatImage> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        resolve({ name: file.name || 'Изображение', size: file.size, url: reader.result });
      } else {
        reject(new Error('Не удалось прочитать изображение.'));
      }
    };
    reader.onerror = () => reject(new Error('Не удалось прочитать изображение.'));
    reader.readAsDataURL(file);
  });
}

export async function attachImages(existing: ChatImage[], files: File[]) {
  if (existing.length + files.length > MAX_FILES) {
    throw new Error('Прикрепите не больше четырёх изображений.');
  }
  let size = existing.reduce((sum, image) => sum + image.size, 0);
  for (const file of files) {
    if (!/^image\/(png|jpeg|webp|gif)$/i.test(file.type) && !/\.(png|jpe?g|webp|gif)$/i.test(file.name)) {
      throw new Error('Поддерживаются изображения PNG, JPEG, WebP и GIF.');
    }
    if (file.size > MAX_SIZE) throw new Error('Изображение должно быть не больше 4 МБ.');
    size += file.size;
  }
  if (size > MAX_TOTAL_SIZE) throw new Error('Суммарный размер изображений должен быть не больше 8 МБ.');
  return [...existing, ...await Promise.all(files.map(readImage))];
}
