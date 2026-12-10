// For display in text nodes only, never as HTML or a URL. Keep JSON string
// quoting while making invisible direction and formatting controls explicit.
export function quoteArchiveText(text) {
  return JSON.stringify(text).replace(/[\u007f-\u009f\u061c\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/g,
    char => "\\u" + char.charCodeAt(0).toString(16).padStart(4, "0"));
}
