import tailwindcss from 'tailwindcss';
import autoprefixer from 'autoprefixer';
import hasMarks from './postcss-has-marks.js';

export default {
  plugins: [tailwindcss, hasMarks, autoprefixer],
}
