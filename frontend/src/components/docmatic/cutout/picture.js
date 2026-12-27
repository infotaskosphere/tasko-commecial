// Drawing a finished cut-out: the brush strokes on top of the model's result, then the chosen background.

export function canvasOf(width, height) {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  return canvas;
}

export const blobOf = (canvas, type = 'image/png', quality) => new Promise((resolve, reject) => {
  canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('This picture is too large for this computer.'))), type, quality);
});

// the original, at the size of the cut-out
export async function originalOf(file, width, height) {
  const bitmap = await createImageBitmap(file);
  const canvas = canvasOf(width, height);
  const ctx = canvas.getContext('2d');
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(bitmap, 0, 0, width, height);
  bitmap.close();
  return canvas;
}

export function paintStroke(cut, original, { mode, size, points }) {
  const ctx = cut.getContext('2d');
  ctx.save();
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.lineWidth = size;
  ctx.filter = `blur(${Math.max(0.5, size * 0.04)}px)`;
  ctx.globalCompositeOperation = mode === 'erase' ? 'destination-out' : 'source-over';
  ctx.strokeStyle = mode === 'erase' ? '#000' : ctx.createPattern(original, 'no-repeat');
  ctx.beginPath();
  ctx.moveTo(points[0][0], points[0][1]);
  if (points.length === 1) ctx.lineTo(points[0][0] + 0.01, points[0][1]);
  else points.slice(1).forEach(([x, y]) => ctx.lineTo(x, y));
  ctx.stroke();
  ctx.restore();
}

export async function cutCanvas(base, original, strokes) {
  const bitmap = await createImageBitmap(base);
  const canvas = canvasOf(bitmap.width, bitmap.height);
  canvas.getContext('2d').drawImage(bitmap, 0, 0);
  bitmap.close();
  strokes.forEach((stroke) => paintStroke(canvas, original, stroke));
  return canvas;
}

// the part of the cut-out that is not empty, with a little room around it
export function subjectArea(cut) {
  const scale = Math.min(1, 600 / Math.max(cut.width, cut.height));
  const small = canvasOf(Math.max(1, Math.round(cut.width * scale)), Math.max(1, Math.round(cut.height * scale)));
  const ctx = small.getContext('2d', { willReadFrequently: true });
  ctx.drawImage(cut, 0, 0, small.width, small.height);
  const { data } = ctx.getImageData(0, 0, small.width, small.height);
  let left = small.width; let top = small.height; let right = -1; let bottom = -1;
  for (let y = 0; y < small.height; y += 1) {
    for (let x = 0; x < small.width; x += 1) {
      if (data[(y * small.width + x) * 4 + 3] > 20) {
        left = Math.min(left, x); right = Math.max(right, x); top = Math.min(top, y); bottom = Math.max(bottom, y);
      }
    }
  }
  if (right < 0) return { x: 0, y: 0, w: cut.width, h: cut.height };
  const room = 0.04 * Math.max(right - left, bottom - top);
  const x = Math.max(0, Math.floor((left - room) / scale));
  const y = Math.max(0, Math.floor((top - room) / scale));
  return { x, y, w: Math.min(cut.width, Math.ceil((right + 1 + room) / scale)) - x, h: Math.min(cut.height, Math.ceil((bottom + 1 + room) / scale)) - y };
}

/**
 * Draw the result into `target`. `look`: { background: none|white|colour|picture|blur, colour, picture, blur, shadow }.
 * `area` is the part of the cut-out shown; the target keeps that shape.
 */
export function compose(target, { cut, original, look, area }) {
  const ctx = target.getContext('2d');
  const { width: W, height: H } = target;
  const k = W / area.w;
  ctx.save();
  ctx.clearRect(0, 0, W, H);
  ctx.imageSmoothingQuality = 'high';
  if (look.background === 'white' || look.background === 'colour') {
    ctx.fillStyle = look.background === 'white' ? '#ffffff' : look.colour;
    ctx.fillRect(0, 0, W, H);
  } else if (look.background === 'picture' && look.picture) {
    const s = Math.max(W / look.picture.width, H / look.picture.height);
    ctx.drawImage(look.picture, (W - look.picture.width * s) / 2, (H - look.picture.height * s) / 2, look.picture.width * s, look.picture.height * s);
  } else if (look.background === 'blur' && original) {
    const soft = Math.max(W, H) * (look.blur / 1000);
    ctx.filter = `blur(${soft}px)`;
    // drawn a little larger, so the blur does not fade out at the edges
    ctx.drawImage(original, area.x, area.y, area.w, area.h, -soft * 2, -soft * 2, W + soft * 4, H + soft * 4);
    ctx.filter = 'none';
  }
  if (look.shadow) {
    ctx.shadowColor = 'rgba(0,0,0,0.35)';
    ctx.shadowBlur = Math.max(W, H) * 0.025;
    ctx.shadowOffsetY = Math.max(W, H) * 0.015;
  }
  ctx.drawImage(cut, -area.x * k, -area.y * k, cut.width * k, cut.height * k);
  ctx.restore();
}
