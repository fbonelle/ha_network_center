// A printable page as a PDF file, for where a browser cannot print: the companion app of Home
// Assistant, whose web view has no printing, hands a file to the phone, and the phone prints a PDF.
// The page is laid out by the browser itself in a frame out of sight, painted sheet after sheet,
// each sheet cut between two lines, and written as a PDF of images. Nothing leaves the device.

/** A sheet of paper in CSS pixels (96 to the inch), with its margins. */
interface PaperSheet {
  width: number;
  height: number;
  top: number;
  bottom: number;
}
/** What must stay in one piece on a sheet; a title stays with what follows it. */
interface PaperPiece {
  top: number;
  bottom: number;
  title?: boolean;
}

const PAPER_TEXT_WIDTH = 696;
/** The countries that print on Letter paper; the others use A4. */
const letterCountries = new Set(["US", "CA", "MX", "PR", "CO", "VE", "CL", "PH", "GT", "CR", "PA", "NI", "SV", "HN", "DO"]);

function paperSheet(country?: string | null): PaperSheet {
  return letterCountries.has((country ?? "").toUpperCase()) ? {width: 816, height: 1056, top: 49, bottom: 57} : {width: 794, height: 1123, top: 49, bottom: 57};
}

/**
 * Where to cut a long page into sheets of ``room`` pixels: never through a piece that fits a
 * sheet, never right after a title, and always at the starts asked for. Gives the top of each
 * sheet, then the end.
 */
function paperCuts(pieces: PaperPiece[], starts: number[], end: number, room: number): number[] {
  const cuts = [0];
  while (cuts.at(-1)! < end) {
    const from = cuts.at(-1)!, forced = Math.min(...starts.filter(start => start > from + 1), end);
    if (forced <= from + room) {
      cuts.push(forced);
      continue;
    }
    let cut = from + room;
    for (let moved = true; moved;) {
      moved = false;
      for (const piece of pieces) {
        const alone = piece.title && piece.bottom <= cut && piece.top > from && !pieces.some(other => other.top >= piece.bottom - 1 && other.bottom <= cut && !other.title);
        if ((piece.top < cut && piece.bottom > cut && piece.bottom - piece.top <= room && piece.top > from) || alone) {
          cut = piece.top;
          moved = true;
        }
      }
    }
    // A piece longer than a sheet is cut where the sheet ends.
    cuts.push(cut > from ? cut : from + room);
  }
  return cuts;
}

/** A PDF file of images, one JPEG a page, on sheets of the given size. */
function pdfOfImages(images: {bytes: Uint8Array; width: number; height: number}[], sheet: {width: number; height: number}, title: string): Uint8Array {
  const encoder = new TextEncoder(), parts: Uint8Array[] = [], offsets: number[] = [];
  let length = 0;
  const write = (part: string | Uint8Array) => {
    const bytes = typeof part === "string" ? encoder.encode(part) : part;
    parts.push(bytes);
    length += bytes.length;
  };
  const object = (body: string, stream?: Uint8Array) => {
    offsets.push(length);
    write(offsets.length + " 0 obj\n" + body + "\n");
    if (stream) {
      write("stream\n");
      write(stream);
      write("\nendstream\n");
    }
    write("endobj\n");
  };
  // A point is 1/72 of an inch, a CSS pixel 1/96.
  const size = [sheet.width, sheet.height].map(value => (value * .75).toFixed(2)), first = 4;
  write("%PDF-1.4\n%\u00e2\u00e3\u00cf\u00d3\n");
  object("<< /Type /Catalog /Pages 2 0 R >>");
  object(`<< /Type /Pages /Count ${images.length} /Kids [${images.map((_, place) => first + place * 3 + " 0 R").join(" ")}] >>`);
  // The title in UTF-16, which holds every language.
  object("<< /Title <FEFF" + Array.from({length: title.length}, (_, place) => title.charCodeAt(place).toString(16).padStart(4, "0")).join("").toUpperCase() + "> /Producer (Network Center) >>");
  images.forEach((image, place) => {
    const number = first + place * 3, drawing = encoder.encode(`q ${size[0]} 0 0 ${size[1]} 0 0 cm /Sheet Do Q`);
    object(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${size[0]} ${size[1]}] /Resources << /XObject << /Sheet ${number + 2} 0 R >> >> /Contents ${number + 1} 0 R >>`);
    object(`<< /Length ${drawing.length} >>`, drawing);
    object(`<< /Type /XObject /Subtype /Image /Width ${image.width} /Height ${image.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${image.bytes.length} >>`, image.bytes);
  });
  const table = length;
  write(`xref\n0 ${offsets.length + 1}\n0000000000 65535 f \n` + offsets.map(offset => String(offset).padStart(10, "0") + " 00000 n \n").join("")
    + `trailer\n<< /Size ${offsets.length + 1} /Root 1 0 R /Info 3 0 R >>\nstartxref\n${table}\n%%EOF\n`);
  const file = new Uint8Array(length);
  let at = 0;
  for (const part of parts) {
    file.set(part, at);
    at += part.length;
  }
  return file;
}

/** One thing painted on a sheet, at its place in the whole page. */
type PaperStroke = {top: number; paint(context: CanvasRenderingContext2D): void};

/** The texts and the lines of a page the browser laid out, where it put them; its styles are read here, since they leave with it. */
function paperStrokes(page: Document): PaperStroke[] {
  const strokes: PaperStroke[] = [], view = page.defaultView!, measure = page.createElement("canvas").getContext("2d")!;
  const line = (left: number, top: number, width: number, height: number, color: string) => {
    if (width > 0 && height > 0) strokes.push({top, paint: context => {
      context.fillStyle = color;
      context.fillRect(left, top, width, height);
    }});
  };
  for (const element of page.body.querySelectorAll<HTMLElement>("*")) {
    const style = view.getComputedStyle(element), box = element.getBoundingClientRect(), side = (name: string) => parseFloat(style.getPropertyValue(`border-${name}-width`)) || 0;
    const radius = parseFloat(style.borderTopLeftRadius) || 0, edge = side("top"), color = style.borderTopColor;
    if (radius && edge) {
      strokes.push({top: box.top, paint: context => {
        context.strokeStyle = color;
        context.lineWidth = edge;
        context.beginPath();
        // An older browser draws the box with square corners.
        if (context.roundRect) context.roundRect(box.left + .5, box.top + .5, box.width - 1, box.height - 1, radius);
        else context.rect(box.left + .5, box.top + .5, box.width - 1, box.height - 1);
        context.stroke();
      }});
      continue;
    }
    line(box.left, box.top, box.width, edge, color);
    line(box.left, box.bottom - side("bottom"), box.width, side("bottom"), style.borderBottomColor);
    line(box.left, box.top, side("left"), box.height, style.borderLeftColor);
    line(box.right - side("right"), box.top, side("right"), box.height, style.borderRightColor);
  }
  const walker = page.createTreeWalker(page.body, NodeFilter.SHOW_TEXT), range = page.createRange();
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.textContent ?? "", style = view.getComputedStyle(node.parentElement!), color = style.color, font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    measure.font = font;
    const rise = measure.measureText("x").fontBoundingBoxAscent;
    const write = (from: number, to: number) => {
      range.setStart(node!, from);
      range.setEnd(node!, to);
      const boxes = range.getClientRects();
      // A word the browser broke between two lines is written letter by letter.
      if (boxes.length > 1 && to - from > 1) for (let place = from; place < to; place++) write(place, place + 1);
      else if (boxes.length) {
        const {left, top} = boxes[0], word = text.slice(from, to);
        strokes.push({top, paint: context => {
          context.font = font;
          context.fillStyle = color;
          context.fillText(word, left, top + rise);
        }});
      }
    };
    for (const word of text.matchAll(/\S+/g)) write(word.index, word.index + word[0].length);
  }
  return strokes;
}

/** Lays a page out in a frame out of sight, as wide as the text of a sheet, and reads it before the frame leaves. */
function withPaperFrame<T>(html: string, read: (page: Document) => T): Promise<T> {
  return new Promise((resolve, reject) => {
    const frame = document.createElement("iframe");
    frame.setAttribute("aria-hidden", "true");
    frame.tabIndex = -1;
    frame.style.cssText = `position:fixed;inset-inline-start:-10000px;inset-block-start:0;width:${PAPER_TEXT_WIDTH}px;height:10px;border:0;visibility:hidden`;
    frame.onload = () => {
      try {
        const page = frame.contentDocument;
        if (!page) throw new Error("no page");
        // The page then reads as on paper, without the margins it takes on a screen.
        page.body.dataset.paper = "";
        resolve(read(page));
      } catch (error) {
        reject(error);
      } finally {
        frame.remove();
      }
    };
    frame.srcdoc = html;
    document.body.append(frame);
  });
}

/** A page as a PDF, its sheets numbered. */
async function pagePdf(html: string, sheet: PaperSheet): Promise<Uint8Array> {
  const {strokes, cuts, title} = await withPaperFrame(html, page => {
    const place = (element: Element, title = false): PaperPiece => {
      const {top, bottom} = element.getBoundingClientRect();
      return {top, bottom, title};
    };
    const pieces = [...[...page.querySelectorAll("header,p,ol,tr,footer")].map(element => place(element)), ...[...page.querySelectorAll("h2,h3")].map(element => place(element, true)),
      // A branch of the tree is as tall as all it carries: its own line is what stays in one piece.
      ...[...page.querySelectorAll(".tree li")].map(element => ({top: place(element).top, bottom: place(element.querySelector("ul") ?? element)[element.querySelector("ul") ? "top" : "bottom"]}))];
    const painted = paperStrokes(page), starts = [...page.querySelectorAll(".page")].map(element => element.getBoundingClientRect().top);
    return {strokes: painted, title: page.title,
      cuts: paperCuts(pieces, starts, page.body.getBoundingClientRect().bottom, sheet.height - sheet.top - sheet.bottom)};
  });
  const scale = 2, canvas = document.createElement("canvas"), context = canvas.getContext("2d")!, images: {bytes: Uint8Array; width: number; height: number}[] = [];
  canvas.width = sheet.width * scale;
  canvas.height = sheet.height * scale;
  for (let number = 1; number < cuts.length; number++) {
    const from = cuts[number - 1], to = cuts[number];
    context.setTransform(scale, 0, 0, scale, 0, 0);
    context.fillStyle = "#fff";
    context.fillRect(0, 0, sheet.width, sheet.height);
    context.fillStyle = "#435362";
    context.font = "12px system-ui, sans-serif";
    context.textAlign = "right";
    context.fillText(number + " / " + (cuts.length - 1), (sheet.width + PAPER_TEXT_WIDTH) / 2, sheet.height - 26);
    context.textAlign = "left";
    context.translate((sheet.width - PAPER_TEXT_WIDTH) / 2, sheet.top - from);
    // A line that crosses a cut, as the side of the tree does, shows on both sheets.
    context.save();
    context.beginPath();
    context.rect(-20, from, PAPER_TEXT_WIDTH + 40, to - from);
    context.clip();
    for (const stroke of strokes) if (stroke.top < to) stroke.paint(context);
    context.restore();
    const image = await new Promise<Blob | null>(done => canvas.toBlob(done, "image/jpeg", .9));
    if (!image) throw new Error("no image");
    images.push({bytes: new Uint8Array(await image.arrayBuffer()), width: canvas.width, height: canvas.height});
  }
  return pdfOfImages(images, sheet, title);
}

/** Hands a content to the browser as a file to keep. */
function downloadFile(content: BlobPart, type: string, name: string) {
  const url = URL.createObjectURL(new Blob([content], {type})), link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  // The Android app reads the address again before it saves the file: it stays valid long enough.
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** Prints a page the browser holds apart from the panel, whose own page is left as it is. */
function printPage(html: string, title: string) {
  document.getElementById("network-center-print")?.remove();
  const frame = document.createElement("iframe");
  frame.id = "network-center-print";
  frame.title = title;
  frame.setAttribute("aria-hidden", "true");
  frame.tabIndex = -1;
  // Out of sight and not `display:none`, which some browsers print as a blank page.
  frame.style.cssText = "position:fixed;inset-inline-end:0;inset-block-end:0;width:1px;height:1px;border:0;opacity:0;pointer-events:none";
  frame.onload = () => {
    const view = frame.contentWindow;
    if (!view) return;
    view.addEventListener("afterprint", () => setTimeout(() => frame.remove(), 0));
    view.focus();
    view.print();
  };
  frame.srcdoc = html;
  document.body.append(frame);
}

/**
 * What a device can do with a PDF: ``share`` opens the share sheet of the phone, where printing is
 * offered (the iPhone app does it for any file it downloads, a browser when it can share files),
 * ``download`` keeps the file.
 */
function pdfRoute(app: boolean): "share" | "download" {
  const page = window as unknown as {webkit?: {messageHandlers?: {externalBus?: unknown}}};
  if (app) return page.webkit?.messageHandlers?.externalBus ? "share" : "download";
  const file = new File([new Uint8Array(1)], "network-center.pdf", {type: "application/pdf"});
  return matchMedia("(pointer: coarse)").matches && !!navigator.canShare?.({files: [file]}) ? "share" : "download";
}

/** Gives a PDF to its reader; whether it was kept as a file, which is then to be told. */
async function handPdf(pdf: Uint8Array, name: string, app: boolean): Promise<boolean> {
  const bytes = pdf as Uint8Array<ArrayBuffer>, route = pdfRoute(app);
  if (route === "share" && !app) {
    try {
      await navigator.share({files: [new File([bytes], name, {type: "application/pdf"})]});
      return false;
    } catch (error) {
      // Closed without choosing, there is nothing more to do; a browser that refuses to share keeps the file.
      if ((error as {name?: string} | null)?.name === "AbortError") return false;
    }
  }
  downloadFile(bytes, "application/pdf", name);
  return route !== "share" || !app;
}
