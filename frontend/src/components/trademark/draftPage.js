// A trademark draft is plain text until it is edited in the Word editor; from then on it is a page (HTML).
const escape = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

// laid out as its Word file is (backend/tm_drafting.py text_html): the two title lines centred and bold
export const textPage = (body) => String(body || '').split('\n').map((line, i) => (
  i < 2 && line.trim()
    ? `<p style="text-align:center"><b>${escape(line)}</b></p>`
    : `<p style="white-space:pre-wrap">${escape(line) || '<br>'}</p>`
)).join('');

// the words of a page, a line for each paragraph and table row. DOMParser runs nothing that is in the page.
export const pageText = (html) => {
  const doc = new DOMParser().parseFromString(String(html || ''), 'text/html');
  doc.querySelectorAll('p,div,h1,h2,h3,h4,h5,h6,li,tr,blockquote').forEach((n) => n.append('\n'));
  doc.querySelectorAll('br').forEach((n) => { if (n.nextSibling) n.replaceWith('\n'); else n.remove(); });
  doc.querySelectorAll('td,th').forEach((n) => { if (n.nextElementSibling) n.append('\t'); });
  return doc.body.textContent.replace(/\n{3,}/g, '\n\n').replace(/\n+$/, '').slice(0, 60000);
};
