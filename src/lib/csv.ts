const BOM = '\uFEFF';
const DELIMITERS = [';', ',', '\t'] as const;

export interface CsvParseResult {
  rows: string[][];
  delimiter: string;
}

export interface ParsedDateValue {
  date: string;
  time?: string;
}

function pad2(value: number) {
  return String(value).padStart(2, '0');
}

function dateKey(year: number, month: number, day: number) {
  return `${year}-${pad2(month)}-${pad2(day)}`;
}

function parseDelimited(text: string, delimiter: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = '';
  let inQuotes = false;

  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];

    if (inQuotes) {
      if (char === '"') {
        if (text[index + 1] === '"') {
          field += '"';
          index += 1;
        } else {
          inQuotes = false;
        }
      } else {
        field += char;
      }
      continue;
    }

    if (char === '"' && field.trim() === '') {
      field = '';
      inQuotes = true;
    } else if (char === delimiter) {
      row.push(field);
      field = '';
    } else if (char === '\n' || char === '\r') {
      if (char === '\r' && text[index + 1] === '\n') index += 1;
      row.push(field);
      rows.push(row);
      row = [];
      field = '';
    } else {
      field += char;
    }
  }

  if (field !== '' || row.length > 0) {
    row.push(field);
    rows.push(row);
  }

  return rows;
}

function delimiterScore(rows: string[][]) {
  const counts = rows.map((row) => row.length).filter((count) => count > 0);
  if (!counts.length) return { fields: 1, consistency: 0, rows: 0 };

  const frequencies = new Map<number, number>();
  for (const count of counts) frequencies.set(count, (frequencies.get(count) ?? 0) + 1);

  let fields = 1;
  let modeCount = 0;
  for (const [value, count] of frequencies) {
    if (count > modeCount || (count === modeCount && value > fields)) {
      fields = value;
      modeCount = count;
    }
  }

  return { fields, consistency: modeCount / counts.length, rows: counts.length };
}

export function detectDelimiter(text: string) {
  const sample = text.slice(0, 50000);
  let best = { delimiter: ',', score: -1 };

  for (const delimiter of DELIMITERS) {
    const rows = parseDelimited(sample, delimiter).filter((row) =>
      row.some((cell) => cell.trim() !== ''),
    );
    if (!rows.length) continue;
    const { fields, consistency, rows: rowCount } = delimiterScore(rows);
    const score = fields > 1 ? fields * 1000 + consistency * 100 + rowCount : 0;
    if (score > best.score) best = { delimiter, score };
  }

  return best.delimiter;
}

export function parseCsv(text: string): CsvParseResult {
  const clean = text.replace(/^\uFEFF/, '');
  const separatorHint = clean.match(/^sep=([,;\t])\r?\n/i);
  const body = separatorHint ? clean.slice(separatorHint[0].length) : clean;
  const delimiter = separatorHint ? separatorHint[1] : detectDelimiter(body);
  const rows = parseDelimited(body, delimiter).filter((row) =>
    row.some((cell) => cell.trim() !== ''),
  );
  return { rows, delimiter };
}

function guardFormula(value: string) {
  return /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
}

function escapeCsvCell(value: string, delimiter: string) {
  const text = guardFormula(String(value ?? ''));
  if (
    text.includes('"') ||
    text.includes('\n') ||
    text.includes('\r') ||
    text.includes(delimiter)
  ) {
    return `"${text.replace(/"/g, '""')}"`;
  }
  return text;
}

export function stripCsvCell(value: string) {
  return /^'[=+\-@\t\r]/.test(value) ? value.slice(1) : value;
}

export function formatCsv(rows: string[][], delimiter = ';') {
  return (
    rows
      .map((row) => row.map((cell) => escapeCsvCell(cell, delimiter)).join(delimiter))
      .join('\r\n') + '\r\n'
  );
}

export async function readCsvFile(file: File) {
  const buffer = await file.arrayBuffer();
  const bytes = new Uint8Array(buffer);

  if (bytes[0] === 0xff && bytes[1] === 0xfe) {
    return new TextDecoder('utf-16le').decode(buffer);
  }
  if (bytes[0] === 0xfe && bytes[1] === 0xff) {
    return new TextDecoder('utf-16be').decode(buffer);
  }

  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(buffer);
  } catch {
    return new TextDecoder('windows-1251').decode(buffer);
  }
}

export function downloadCsvFile(filename: string, content: string) {
  const blob = new Blob([BOM + content], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function buildDate(year: number, month: number, day: number, time?: string) {
  if (year < 1900 || year > 2200 || month < 1 || month > 12 || day < 1 || day > 31) {
    return undefined;
  }
  const date = new Date(year, month - 1, day);
  if (
    date.getFullYear() !== year ||
    date.getMonth() !== month - 1 ||
    date.getDate() !== day
  ) {
    return undefined;
  }
  return { date: dateKey(year, month, day), time };
}

function timePair(hours: number, minutes: number) {
  if (hours < 0 || hours > 23 || minutes < 0 || minutes > 59) return undefined;
  return `${pad2(hours)}:${pad2(minutes)}`;
}

export function parseDateCell(rawValue: string): ParsedDateValue | undefined {
  const raw = stripCsvCell(rawValue).trim();
  if (!raw) return undefined;

  if (/(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw) && /^\d{4}-\d{2}-\d{2}[T ]/.test(raw)) {
    const date = new Date(raw);
    if (!Number.isNaN(date.getTime())) {
      return {
        date: dateKey(date.getFullYear(), date.getMonth() + 1, date.getDate()),
        time: timePair(date.getHours(), date.getMinutes()),
      };
    }
  }

  let match = raw.match(
    /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T\s]+(\d{1,2}):(\d{2})(?::\d{2})?)?/,
  );
  if (match) {
    const time =
      match[4] !== undefined ? timePair(Number(match[4]), Number(match[5])) : undefined;
    if (match[4] !== undefined && !time) return undefined;
    return buildDate(Number(match[1]), Number(match[2]), Number(match[3]), time);
  }

  match = raw.match(/^(\d{4})(\d{2})(\d{2})$/);
  if (match) return buildDate(Number(match[1]), Number(match[2]), Number(match[3]));

  match = raw.match(
    /^(\d{1,2})[-./](\d{1,2})[-./](\d{2,4})(?:[\s,T]+(\d{1,2}):(\d{2})(?::\d{2})?)?/,
  );
  if (match) {
    let day = Number(match[1]);
    let month = Number(match[2]);
    const year = Number(match[3]) < 100 ? 2000 + Number(match[3]) : Number(match[3]);

    if (day > 12 && month <= 12) {
      // dd.mm.yyyy
    } else if (month > 12 && day <= 12) {
      day = Number(match[2]);
      month = Number(match[1]);
    }

    const time =
      match[4] !== undefined ? timePair(Number(match[4]), Number(match[5])) : undefined;
    if (match[4] !== undefined && !time) return undefined;
    return buildDate(year, month, day, time);
  }

  if (/^\d{4,5}(?:[.,]\d+)?$/.test(raw)) {
    const serial = Number(raw.replace(',', '.'));
    if (serial >= 20000 && serial < 80000) {
      const date = new Date(Date.UTC(1899, 11, 30) + Math.round(serial * 86400000));
      const hasTime = Math.abs(serial - Math.round(serial)) > 0.00001;
      const time = hasTime ? timePair(date.getUTCHours(), date.getUTCMinutes()) : undefined;
      return buildDate(date.getUTCFullYear(), date.getUTCMonth() + 1, date.getUTCDate(), time);
    }
  }

  if (/\d{4}/.test(raw)) {
    const parsed = Date.parse(raw);
    if (!Number.isNaN(parsed)) {
      const date = new Date(parsed);
      return {
        date: dateKey(date.getFullYear(), date.getMonth() + 1, date.getDate()),
        time: /\d{1,2}:\d{2}/.test(raw) ? timePair(date.getHours(), date.getMinutes()) : undefined,
      };
    }
  }

  return undefined;
}

export function parseTimeCell(rawValue: string): string | undefined {
  const raw = stripCsvCell(rawValue).trim();
  if (!raw) return undefined;

  if (/(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw) && /^\d{4}-\d{2}-\d{2}[T ]/.test(raw)) {
    const date = new Date(raw);
    if (!Number.isNaN(date.getTime())) return timePair(date.getHours(), date.getMinutes());
  }

  if (!raw.includes(':') && /\d{1,4}[./]\d{1,2}[./]\d{1,4}/.test(raw)) return undefined;

  const colonMatch = raw.match(/(\d{1,2}):(\d{2})(?::\d{2})?\s*([AaPp][Mm])?/);
  if (colonMatch) {
    let hours = Number(colonMatch[1]);
    const minutes = Number(colonMatch[2]);
    const suffix = colonMatch[3]?.toUpperCase();
    if (suffix === 'PM' && hours < 12) hours += 12;
    if (suffix === 'AM' && hours === 12) hours = 0;
    return timePair(hours, minutes);
  }

  const dotMatch = raw.match(/^(\d{1,2})\.(\d{2})$/);
  if (dotMatch) return timePair(Number(dotMatch[1]), Number(dotMatch[2]));

  return undefined;
}

export function parseNumberCell(rawValue: string): number | undefined {
  const raw = stripCsvCell(rawValue).trim();
  if (!raw) return undefined;

  let clean = raw.replace(/[\s\u00a0]/g, '');
  if (clean.includes(',') && clean.includes('.')) clean = clean.replace(/,/g, '');
  else clean = clean.replace(',', '.');

  const match = clean.match(/-?\d+(?:\.\d+)?/);
  if (!match) return undefined;
  const value = Number(match[0]);
  return Number.isFinite(value) ? value : undefined;
}

export function parseIntegerCell(rawValue: string): number | undefined {
  const value = parseNumberCell(rawValue);
  if (value === undefined) return undefined;
  const rounded = Math.round(value);
  return rounded > 0 ? rounded : undefined;
}
