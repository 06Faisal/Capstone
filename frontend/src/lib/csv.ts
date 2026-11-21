/**
 * CSV files for audits (deliveries, temperature logs), opened in Excel or Google Sheets.
 *
 * A cell starting with = + - @ (or a tab or carriage return) would run as a formula when the file is opened, so a shop
 * name like `=HYPERLINK(...)` typed into an order could act on the reader's computer. Such cells get a leading ' so they
 * stay plain text. Cells with commas, quotes or line breaks are quoted.
 */
type Cell = string | number | boolean | null | undefined;

export function csvCell(value: Cell): string {
  let text = value === null || value === undefined ? "" : String(value);
  if (/^[=+\-@\t\r]/.test(text) && !/^-?\d+(\.\d+)?$/.test(text)) text = `'${text}`;  // negative numbers stay numbers
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function toCsv(header: string[], rows: Cell[][]): string {
  return [header, ...rows].map((r) => r.map(csvCell).join(",")).join("\r\n") + "\r\n";
}

/** Saves the text as a file through the browser. The byte-order mark makes Excel read ₹ and ° correctly. */
export function download(filename: string, csv: string) {
  const url = URL.createObjectURL(new Blob(["﻿", csv], { type: "text/csv;charset=utf-8" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
