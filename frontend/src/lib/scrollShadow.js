// Soft shadows at the top and bottom edge of a scrolling box, shown only while there is more to scroll to.
// Pure CSS (no JavaScript, no listeners): the box never looks cut off, it looks like it continues.
export function scrollShadow(bg = '#ffffff') {
  const ink = 'rgba(15,23,42,.20)';
  return {
    backgroundColor: bg,
    background: [
      `linear-gradient(${bg} 30%, transparent) 0 0 / 100% 36px no-repeat local`,
      `linear-gradient(transparent, ${bg} 70%) 0 100% / 100% 36px no-repeat local`,
      `radial-gradient(farthest-side at 50% 0, ${ink}, transparent) 0 0 / 100% 12px no-repeat scroll`,
      `radial-gradient(farthest-side at 50% 100%, ${ink}, transparent) 0 100% / 100% 12px no-repeat scroll`,
    ].join(', '),
  };
}
