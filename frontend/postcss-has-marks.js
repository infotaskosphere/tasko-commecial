// Rewrites `:has(x)` for the conditions listed in src/lib/hasConditions.js into a test for the mark that
// src/lib/hasMarks.js keeps on the element. Specificity stays exactly what `:has(x)` had, so no rule starts
// winning or losing against another: `:where()` adds nothing, and the never-needed second half of `:is(*, …)`
// carries the weight of x.
import { HAS_CONDITIONS, conditionKey } from './src/lib/hasConditions.js';

const INDEX = new Map(HAS_CONDITIONS.map((condition, index) => [conditionKey(condition), index]));

// [ids, classes/attributes/pseudo-classes, element names] of the heaviest selector in the condition.
export function specificity(condition) {
  const weigh = (selector) => {
    let rest = selector.replace(/\\./g, 'x');
    const take = (pattern) => { let n = 0; rest = rest.replace(pattern, () => { n += 1; return ' '; }); return n; };
    const attributes = take(/\[(?:"[^"]*"|'[^']*'|[^\]"'])*\]/g);
    const pseudos = take(/:[a-z-]+(\([^()]*\))?/gi);
    const ids = take(/#[\w-]+/g);
    const classes = take(/\.[\w-]+/g);
    const names = take(/[a-z][\w-]*/gi);
    return [ids, classes + attributes + pseudos, names];
  };
  return condition.split(/,(?![^[]*\])/).map(weigh)
    .sort((a, b) => b[0] - a[0] || b[1] - a[1] || b[2] - a[2])[0];
}

export function markSelector(condition) {
  const index = INDEX.get(conditionKey(condition));
  if (index === undefined) return null;
  const [ids, classes, names] = specificity(HAS_CONDITIONS[index]);
  const compounds = Array(Math.max(names, 1)).fill(names ? 'x-none' : '');
  compounds[compounds.length - 1] += '#x-none'.repeat(ids) + '.x-none'.repeat(classes);
  return `:where([data-has~="k${index}"]):is(*,${compounds.join(' ')})`;
}

export function rewriteSelector(selector) {
  let out = '';
  let from = 0;
  for (let at = selector.indexOf(':has(', from); at !== -1; at = selector.indexOf(':has(', from)) {
    let end = at + 5;
    for (let depth = 1; depth && end < selector.length; end += 1) {
      if (selector[end] === '(') depth += 1;
      if (selector[end] === ')') depth -= 1;
    }
    const written = selector.slice(at, end);
    // `.[\&\:has\(x\)]` is a class NAME and has a backslash before the colon, so it is never matched here.
    out += selector.slice(from, at) + (markSelector(written.slice(5, -1)) || written);
    from = end;
  }
  return out + selector.slice(from);
}

const plugin = () => ({
  postcssPlugin: 'has-marks',
  OnceExit(root) {
    root.walkRules((rule) => {
      if (rule.selector.includes(':has(')) rule.selector = rewriteSelector(rule.selector);
    });
  },
});
plugin.postcss = true;

export default plugin;
