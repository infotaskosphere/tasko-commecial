// The DocMatic list, under our own groups. `accept` is what may be added; `out` is what comes back.
// `one`: works on a single file at a time.
import {
  Archive, Camera, Crop, Droplet, EyeOff, FileCheck2, FileDiff, FileDown, FileImage, FileInput,
  FileMinus2, FileOutput, Eraser, FileSpreadsheet, FileText, Files, Hash, Languages, LayoutGrid, Lock,
  MonitorPlay, PenLine, PenTool, RotateCw, ScanText, Scissors, Sparkles, Unlock, Wrench, Workflow, FormInput, Globe,
} from 'lucide-react';

export const GROUPS = [
  ['organise', 'Organise'], ['optimise', 'Optimise'], ['to', 'Convert to PDF'], ['from', 'Convert from PDF'],
  ['edit', 'Edit'], ['security', 'Security'], ['ai', 'AI & automation'], ['cutout', 'Remove background'],
];

const t = (key, group, icon, name, hint, accept, out) => ({ key, group, icon, name, hint, accept, out });
const PDF = '.pdf';
const ONE = new Set(['edit', 'sign', 'redact', 'crop', 'forms']);
export const TOOLS = [
  t('merge', 'organise', Files, 'Merge', 'Join files in your order', '.pdf,.doc,.docx', 'pdf'),
  t('split', 'organise', Scissors, 'Split PDF', 'By pages or ranges', PDF, 'pdf'),
  t('remove', 'organise', FileMinus2, 'Remove pages', 'Drop the pages you pick', PDF, 'pdf'),
  t('extract', 'organise', FileOutput, 'Extract pages', 'Keep only some pages', PDF, 'pdf'),
  t('organise', 'organise', LayoutGrid, 'Organise pages', 'Reorder, rotate, add', PDF, 'pdf'),
  t('scan', 'organise', Camera, 'Scan to PDF', 'Phone photos to straight pages', '.jpg,.jpeg,.png,.webp,.bmp,.tif,.tiff', 'pdf'),
  t('compress', 'optimise', Archive, 'Compress PDF', 'Smaller file size', PDF, 'pdf'),
  t('repair', 'optimise', Wrench, 'Repair PDF', 'Recover a damaged file', PDF, 'pdf'),
  t('ocr', 'optimise', ScanText, 'OCR PDF', 'Make scans searchable', PDF, 'pdf'),
  t('word', 'to', FileText, 'Word to PDF', 'DOC and DOCX', '.doc,.docx', 'pdf'),
  t('jpg', 'to', FileImage, 'JPG to PDF', 'Photos and images', '.jpg,.jpeg,.png,.webp,.bmp,.tif,.tiff', 'pdf'),
  t('ppt', 'to', MonitorPlay, 'PowerPoint to PDF', 'PPT and PPTX', '.ppt,.pptx', 'pdf'),
  t('excel', 'to', FileSpreadsheet, 'Excel to PDF', 'XLS and XLSX', '.xls,.xlsx', 'pdf'),
  t('html', 'to', Globe, 'HTML to PDF', 'A saved page or an address', '.html,.htm', 'pdf'),
  t('pdfword', 'from', FileInput, 'PDF to Word', 'Editable DOCX', PDF, 'docx'),
  t('pdfjpg', 'from', FileImage, 'PDF to JPG', 'Each page as an image', PDF, 'jpg'),
  t('pdfppt', 'from', MonitorPlay, 'PDF to PowerPoint', 'Editable slides', PDF, 'pptx'),
  t('pdfexcel', 'from', FileSpreadsheet, 'PDF to Excel', 'Tables into sheets', PDF, 'xlsx'),
  t('pdfa', 'from', FileCheck2, 'PDF to PDF/A', 'For long-term filing', PDF, 'pdf'),
  t('markdown', 'from', FileDown, 'PDF to Markdown', 'Plain structured text', PDF, 'md'),
  t('rotate', 'edit', RotateCw, 'Rotate PDF', 'Turn pages upright', PDF, 'pdf'),
  t('numbers', 'edit', Hash, 'Page numbers', 'Position and style', PDF, 'pdf'),
  t('watermark', 'edit', Droplet, 'Watermark', 'Text or a stamp image', PDF, 'pdf'),
  t('crop', 'edit', Crop, 'Crop PDF', 'Trim the margins', PDF, 'pdf'),
  t('edit', 'edit', PenLine, 'Edit PDF', 'Add text, images, shapes', PDF, 'pdf'),
  t('forms', 'edit', FormInput, 'PDF forms', 'Fill in or make fields', PDF, 'pdf'),
  t('unlock', 'security', Unlock, 'Unlock PDF', 'Remove its password', PDF, 'pdf'),
  t('protect', 'security', Lock, 'Protect PDF', 'Set a password', PDF, 'pdf'),
  t('sign', 'security', PenTool, 'Sign PDF', 'Place your signature', PDF, 'pdf'),
  t('redact', 'security', EyeOff, 'Redact PDF', 'Black out for good', PDF, 'pdf'),
  t('compare', 'security', FileDiff, 'Compare PDF', 'Two versions side by side', PDF, 'pdf'),
  t('summary', 'ai', Sparkles, 'AI summary', 'The points of a document', '.pdf,.doc,.docx', 'docx'),
  t('translate', 'ai', Languages, 'Translate', 'Into another language', '.pdf,.doc,.docx', 'docx'),
  t('cutout', 'cutout', Eraser, 'Remove background', 'Cut out any photo', '.jpg,.jpeg,.png,.webp,.bmp,.gif,.avif', 'png'),
  t('workflow', 'ai', Workflow, 'Workflow', 'Run tools one after another', '.pdf,.doc,.docx,.ppt,.pptx,.xls,.xlsx,.jpg,.jpeg,.png', 'pdf'),
].map((x) => ({ ...x, one: ONE.has(x.key) }));

