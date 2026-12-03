import React, { useState } from "react";
import {
  Upload,
  Image as ImageIcon,
  Check,
  Trash2,
  Search,
  ExternalLink,
  Layers,
  X
} from "lucide-react";
import { toast } from "sonner";
import { STOCK_LIBRARY_MEDIA } from "./studioTemplates";
import { PopupHeader } from "@/components/ui/popup-header";
import { imageFileToDataUrl } from "./imageUpload";

export default function MediaLibraryModal({
  currentValue = "",
  onSelectImage,
  onClose,
  customMedia = [],
  onAddCustomMedia,
  onDeleteCustomMedia,
}) {
  const [tab, setTab] = useState("library"); // 'library' | 'upload' | 'url'
  const [category, setCategory] = useState("All");
  const [search, setSearch] = useState("");
  const [directUrl, setDirectUrl] = useState(currentValue || "");

  // Combine default stock photos and logos with any uploaded items
  const allMedia = [...customMedia, ...STOCK_LIBRARY_MEDIA];

  const filteredMedia = allMedia.filter((item) => {
    if (category !== "All" && item.category !== category) return false;
    if (search.trim()) {
      return (item.title || "").toLowerCase().includes(search.toLowerCase().trim());
    }
    return true;
  });

  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);

  const uploadFile = async (file) => {
    if (!file || busy) return;
    setBusy(true);
    try {
      const dataUri = await imageFileToDataUrl(file);
      const newMedia = {
        id: `med_${Date.now()}`,
        title: (file.name || "Upload").replace(/\.[^/.]+$/, ""),
        category: "Uploads",
        url: dataUri,
      };
      if (onAddCustomMedia) onAddCustomMedia(newMedia);
      onSelectImage(dataUri);
      toast.success("Image uploaded. Save the website to keep it.");
      onClose();
    } catch (err) {
      toast.error(err?.message || "Could not use that image.");
    } finally {
      setBusy(false);
    }
  };
  const handleFileUpload = (e) => { uploadFile(e.target.files?.[0]); e.target.value = ""; };
  const onDrop = (e) => { e.preventDefault(); setDragging(false); uploadFile(e.dataTransfer?.files?.[0]); };

  const handleApplyUrl = () => {
    if (!directUrl.trim()) {
      toast.error("Please enter a valid image address");
      return;
    }
    onSelectImage(directUrl.trim());
    onClose();
  };

  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-950/40 p-4 backdrop-blur-sm">
      <div
        className="relative flex h-[88vh] max-h-[700px] w-full max-w-4xl flex-col overflow-hidden rounded-3xl bg-white shadow-2xl"
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false); }}
        onDrop={onDrop}
      >
        {dragging && (
          <div className="pointer-events-none absolute inset-3 z-20 flex flex-col items-center justify-center rounded-2xl border-4 border-dashed border-blue-500 bg-blue-50/90 text-blue-700">
            <Upload size={36} /><p className="mt-2 text-sm font-bold">Drop the image to upload it</p>
          </div>
        )}
        {busy && (
          <div className="absolute inset-0 z-20 flex items-center justify-center bg-white/70 text-sm font-bold text-slate-700">Preparing image…</div>
        )}
        {/* Header */}
        <PopupHeader icon={ImageIcon} eyebrow="Website Studio" title="Choose or Upload an Image" subtitle="Pick from brand logos, professional royalty-free photos, or upload your own." onClose={onClose} />

        {/* Tab selection */}
        <div className="flex border-b border-slate-100 bg-slate-50 px-6">
          <button
            type="button"
            onClick={() => setTab("library")}
            className={`border-b-2 py-3 px-4 text-xs font-bold transition ${
              tab === "library"
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-900"
            }`}
          >
            Media Library &amp; Logos
          </button>
          <button
            type="button"
            onClick={() => setTab("upload")}
            className={`border-b-2 py-3 px-4 text-xs font-bold transition ${
              tab === "upload"
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-900"
            }`}
          >
            Upload From Device
          </button>
          <button
            type="button"
            onClick={() => setTab("url")}
            className={`border-b-2 py-3 px-4 text-xs font-bold transition ${
              tab === "url"
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-900"
            }`}
          >
            Paste Web Link
          </button>
        </div>

        {/* Tab contents */}
        {tab === "library" && (
          <div className="flex flex-1 flex-col overflow-hidden">
            <div className="flex flex-col gap-3 border-b border-slate-100 p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-1.5 overflow-x-auto">
                {["All", "Logos", "Images", "Uploads"].map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => setCategory(cat)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
                      category === cat ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                    }`}
                  >
                    {cat}
                  </button>
                ))}
              </div>

              <div className="relative w-full sm:w-64">
                <Search size={14} className="absolute left-3 top-2.5 text-slate-400" />
                <input
                  type="text"
                  placeholder="Search photos & logos…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 bg-white py-1.5 pl-8 pr-3 text-xs outline-none focus:border-blue-500"
                />
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-5">
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4">
                <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-blue-300 bg-blue-50/60 p-4 text-center text-blue-700 transition hover:border-blue-500 hover:bg-blue-50">
                  <Upload size={26} />
                  <span className="text-xs font-extrabold">Upload from computer / phone</span>
                  <span className="text-[10px] text-blue-600/80">or drag &amp; drop an image here</span>
                  <input type="file" accept="image/*" className="hidden" onChange={handleFileUpload} />
                </label>
                {filteredMedia.map((item) => {
                  const isSelected = currentValue === item.url;
                  return (
                    <div
                      key={item.id || item.url}
                      onClick={() => {
                        onSelectImage(item.url);
                        onClose();
                      }}
                      className={`group relative flex cursor-pointer flex-col overflow-hidden rounded-2xl border bg-white p-2 shadow-sm transition hover:border-blue-500 hover:shadow-md ${
                        isSelected ? "border-2 border-blue-600 ring-2 ring-blue-500/20" : "border-slate-200"
                      }`}
                    >
                      <div className="flex h-28 w-full items-center justify-center overflow-hidden rounded-xl bg-slate-50 p-2">
                        <img
                          src={item.url}
                          alt={item.title}
                          className="h-full w-full object-contain transition group-hover:scale-105"
                          loading="lazy"
                          onError={(e) => { e.currentTarget.style.display = "none"; e.currentTarget.parentElement.classList.add("media-thumb-failed"); }}
                        />
                        <ImageIcon size={22} className="hidden text-slate-300 [.media-thumb-failed_&]:block" />
                      </div>
                      <div className="mt-2 flex items-center justify-between px-1">
                        <span className="truncate text-xs font-bold text-slate-800">{item.title}</span>
                        {isSelected && <Check size={14} className="text-blue-600 shrink-0" />}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        )}

        {tab === "upload" && (
          <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
            <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-3xl bg-blue-50 text-blue-600">
              <Upload size={28} />
            </div>
            <h3 className="mt-4 text-base font-bold text-slate-900">Upload an image file</h3>
            <p className="mt-1 max-w-sm text-xs text-slate-500">
              PNG, JPG, SVG, WebP or GIF up to 15 MB. Large photos are resized automatically so your website stays fast. You can also drag &amp; drop a file anywhere in this window.
            </p>
            <label className="mt-6 inline-flex cursor-pointer items-center gap-2 rounded-xl bg-blue-600 px-5 py-3 text-xs font-bold text-white shadow-md transition hover:bg-blue-700">
              <Upload size={15} />
              Browse From Computer / Phone
              <input type="file" accept="image/*" className="hidden" onChange={handleFileUpload} />
            </label>
          </div>
        )}

        {tab === "url" && (
          <div className="flex flex-1 flex-col items-center justify-center p-8">
            <div className="w-full max-w-md space-y-4">
              <label className="block text-left">
                <span className="text-xs font-bold text-slate-700">Image Web Address</span>
                <input
                  type="url"
                  placeholder="https://example.com/photo.jpg"
                  value={directUrl}
                  onChange={(e) => setDirectUrl(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-xs outline-none focus:border-blue-500"
                />
              </label>
              {directUrl && (
                <div className="overflow-hidden rounded-xl border border-slate-200 bg-slate-50 p-2">
                  <img src={directUrl} alt="Preview" className="max-h-36 w-full object-contain" />
                </div>
              )}
              <button
                type="button"
                onClick={handleApplyUrl}
                className="w-full rounded-xl bg-blue-600 py-2.5 text-xs font-bold text-white shadow hover:bg-blue-700"
              >
                Use this image
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
