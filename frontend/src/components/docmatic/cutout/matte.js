// Turning the model's rough 1024-pixel matte into a clean cut-out at the picture's full size.
// Plain arrays only, so it runs in a worker and in Node tests alike.

const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);

// bilinear sample of a w×h plane at (x, y) given in that plane's own pixel coordinates
export function sample(plane, w, h, x, y) {
  const x0 = x <= 0 ? 0 : x >= w - 1 ? w - 1 : Math.floor(x);
  const y0 = y <= 0 ? 0 : y >= h - 1 ? h - 1 : Math.floor(y);
  const x1 = x0 < w - 1 ? x0 + 1 : x0;
  const y1 = y0 < h - 1 ? y0 + 1 : y0;
  const fx = clamp01(x - x0);
  const fy = clamp01(y - y0);
  const top = plane[y0 * w + x0] * (1 - fx) + plane[y0 * w + x1] * fx;
  const bottom = plane[y1 * w + x0] * (1 - fx) + plane[y1 * w + x1] * fx;
  return top * (1 - fy) + bottom * fy;
}

export function resize(plane, sw, sh, dw, dh) {
  const out = new Float32Array(dw * dh);
  for (let y = 0; y < dh; y += 1) {
    const from = ((y + 0.5) * sh) / dh - 0.5;
    for (let x = 0; x < dw; x += 1) out[y * dw + x] = sample(plane, sw, sh, ((x + 0.5) * sw) / dw - 0.5, from);
  }
  return out;
}

// mean over a (2r+1) square, edges averaged over what is inside the picture
export function boxMean(src, w, h, r) {
  const across = new Float32Array(w * h);
  for (let y = 0; y < h; y += 1) {
    const row = y * w;
    let sum = 0;
    for (let x = 0; x <= Math.min(r, w - 1); x += 1) sum += src[row + x];
    for (let x = 0; x < w; x += 1) {
      across[row + x] = sum / (Math.min(w - 1, x + r) - Math.max(0, x - r) + 1);
      if (x + r + 1 < w) sum += src[row + x + r + 1];
      if (x - r >= 0) sum -= src[row + x - r];
    }
  }
  const out = new Float32Array(w * h);
  const column = new Float64Array(w);
  for (let y = 0; y <= Math.min(r, h - 1); y += 1) for (let x = 0; x < w; x += 1) column[x] += across[y * w + x];
  for (let y = 0; y < h; y += 1) {
    const n = Math.min(h - 1, y + r) - Math.max(0, y - r) + 1;
    for (let x = 0; x < w; x += 1) out[y * w + x] = column[x] / n;
    if (y + r + 1 < h) for (let x = 0; x < w; x += 1) column[x] += across[(y + r + 1) * w + x];
    if (y - r >= 0) for (let x = 0; x < w; x += 1) column[x] -= across[(y - r) * w + x];
  }
  return out;
}

// the box around everything the matte keeps, as fractions of its sides; null when nothing is kept
export function keptBox(matte, w, h, level = 0.5) {
  let left = w; let top = h; let right = -1; let bottom = -1;
  for (let y = 0; y < h; y += 1) {
    for (let x = 0; x < w; x += 1) {
      if (matte[y * w + x] > level) {
        if (x < left) left = x;
        if (x > right) right = x;
        if (y < top) top = y;
        if (y > bottom) bottom = y;
      }
    }
  }
  return right < 0 ? null : { left: left / w, top: top / h, right: (right + 1) / w, bottom: (bottom + 1) / h };
}

// A second look: when the subject is small in the picture, the model sees it better on a cut around it.
export function closerCrop(box, most = 0.55, margin = 0.08) {
  if (!box) return null;
  const mx = (box.right - box.left) * margin;
  const my = (box.bottom - box.top) * margin;
  const crop = {
    left: Math.max(0, box.left - mx), top: Math.max(0, box.top - my),
    right: Math.min(1, box.right + mx), bottom: Math.min(1, box.bottom + my),
  };
  return (crop.right - crop.left) * (crop.bottom - crop.top) < most ? crop : null;
}

// Use the closer matte only when the two looks agree about what the subject is.
export function mergeCrop(whole, close, size, crop) {
  const x0 = Math.floor(crop.left * size); const x1 = Math.ceil(crop.right * size);
  const y0 = Math.floor(crop.top * size); const y1 = Math.ceil(crop.bottom * size);
  const placed = new Float32Array((x1 - x0) * (y1 - y0));
  let both = 0; let either = 0;
  for (let y = y0; y < y1; y += 1) {
    const cy = (((y + 0.5) / size - crop.top) / (crop.bottom - crop.top)) * size - 0.5;
    for (let x = x0; x < x1; x += 1) {
      const cx = (((x + 0.5) / size - crop.left) / (crop.right - crop.left)) * size - 0.5;
      const v = sample(close, size, size, cx, cy);
      placed[(y - y0) * (x1 - x0) + (x - x0)] = v;
      const a = whole[y * size + x] > 0.5; const b = v > 0.5;
      if (a && b) both += 1;
      if (a || b) either += 1;
    }
  }
  if (!either || both / either < 0.8) return false;
  for (let y = y0; y < y1; y += 1) whole.set(placed.subarray((y - y0) * (x1 - x0), (y - y0 + 1) * (x1 - x0)), y * size + x0);
  return true;
}

// Average the picture down to lw×lh: three colour planes, 0..1.
export function shrinkColours(rgba, W, H, lw, lh) {
  const planes = [new Float32Array(lw * lh), new Float32Array(lw * lh), new Float32Array(lw * lh)];
  const count = new Float32Array(lw * lh);
  const column = new Int32Array(W);
  for (let x = 0; x < W; x += 1) column[x] = Math.min(lw - 1, Math.floor((x * lw) / W));
  for (let y = 0; y < H; y += 1) {
    const row = Math.min(lh - 1, Math.floor((y * lh) / H)) * lw;
    for (let x = 0; x < W; x += 1) {
      const at = row + column[x];
      const p = (y * W + x) * 4;
      planes[0][at] += rgba[p]; planes[1][at] += rgba[p + 1]; planes[2][at] += rgba[p + 2];
      count[at] += 1;
    }
  }
  for (let i = 0; i < lw * lh; i += 1) for (let c = 0; c < 3; c += 1) planes[c][i] /= count[i] * 255;
  return planes;
}

const smooth = (a, b, v) => { const t = clamp01((v - a) / (b - a)); return t * t * (3 - 2 * t); };

/**
 * matte: the model's output, mw×mh, 0..1. rgba: the full picture (its colours at soft edges are cleaned in place).
 * Returns the full-size alpha, 0..255.
 *
 * Only the model's soft edge is worked on. There, each pixel is compared with the colour of the subject and of the
 * background close by: where the two differ clearly, the pixel's own colour says how much of it is subject; where
 * they do not, the model's outline is only firmed up a little. A half-transparent pixel still carries the old
 * background's colour, so that is taken out.
 */
export function refine(matte, mw, mh, rgba, W, H) {
  const scale = Math.min(1, 1024 / Math.max(W, H));
  const lw = Math.max(1, Math.round(W * scale)); const lh = Math.max(1, Math.round(H * scale)); const n = lw * lh;
  const p = resize(matte, mw, mh, lw, lh);
  const planes = shrinkColours(rgba, W, H, lw, lh);
  // colours are averaged on a picture at most 1024 long; the result is worked out at full size
  const times = (x, y) => { const out = new Float32Array(n); for (let i = 0; i < n; i += 1) out[i] = x[i] * y[i]; return out; };
  const R = Math.max(6, Math.round(Math.max(lw, lh) / 80));
  const side = (test) => {
    const w = new Float32Array(n); for (let i = 0; i < n; i += 1) w[i] = test(p[i]) ? 1 : 0;
    const wm = boxMean(w, lw, lh, R);
    const c = planes.map((pl) => boxMean(times(pl, w), lw, lh, R));
    const spread = new Float32Array(n);                       // how much the colour varies on this side
    planes.forEach((pl, k) => {
      const sq = boxMean(times(times(pl, pl), w), lw, lh, R);
      for (let i = 0; i < n; i += 1) if (wm[i] > 1e-3) spread[i] += Math.max(0, sq[i] / wm[i] - (c[k][i] / wm[i]) ** 2);
    });
    for (let i = 0; i < n; i += 1) spread[i] = Math.sqrt(spread[i]) * 255;
    return { w: wm, c, s: spread };
  };
  const F = side((v) => v > 0.93); const B = side((v) => v < 0.07);
  const alpha = new Uint8ClampedArray(W * H);
  const sx = lw / W; const sy = lh / H;
  const f = [0, 0, 0]; const b = [0, 0, 0];
  for (let y = 0; y < H; y += 1) {
    const ly = (y + 0.5) * sy - 0.5;
    for (let x = 0; x < W; x += 1) {
      const lx = (x + 0.5) * sx - 0.5;
      const i = y * W + x;
      let v = sample(p, lw, lh, lx, ly);
      if (v > 0.01 && v < 0.99) {
        const wf = sample(F.w, lw, lh, lx, ly); const wb = sample(B.w, lw, lh, lx, ly);
        if (wf > 1e-3) for (let c = 0; c < 3; c += 1) f[c] = (sample(F.c[c], lw, lh, lx, ly) / wf) * 255;
        let conf = 0;
        if (wf > 1e-3 && wb > 1e-3) {
          let dot = 0; let len = 0;
          for (let c = 0; c < 3; c += 1) {
            b[c] = (sample(B.c[c], lw, lh, lx, ly) / wb) * 255;
            const d = f[c] - b[c]; dot += (rgba[i * 4 + c] - b[c]) * d; len += d * d;
          }
          // trusted only when the two sides differ by clearly more than each varies within itself
          conf = smooth(25, 80, Math.sqrt(len)) * smooth(1.2, 3, Math.sqrt(len) / (sample(F.s, lw, lh, lx, ly) + sample(B.s, lw, lh, lx, ly) + 8));
          if (conf > 0) {
            let seen = clamp01(dot / len);
            // a colour that is neither side's, nor a mix of them (a leaf across a paw), says nothing
            let off = 0;
            for (let c = 0; c < 3; c += 1) off += (rgba[i * 4 + c] - b[c] - seen * (f[c] - b[c])) ** 2;
            conf *= 1 - smooth(0.2, 0.45, Math.sqrt(off / len));
            seen = clamp01(v + Math.max(-0.6, Math.min(0.6, seen - v)));
            v += (seen - v) * conf * 0.85;
          }
        }
        // where colours cannot tell, firm up the model's soft edge a little
        v += (clamp01((v - 0.5) * 1.4 + 0.5) - v) * (1 - conf);
        v = v < 0.04 ? 0 : v > 0.96 ? 1 : v;
        if (v > 0 && v < 1 && conf > 0) for (let c = 0; c < 3; c += 1) rgba[i * 4 + c] += (f[c] - rgba[i * 4 + c]) * (1 - v) * conf;
      } else v = v < 0.5 ? 0 : 1;
      alpha[i] = v * 255;
    }
  }
  return alpha;
}
