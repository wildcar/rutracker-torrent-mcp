// Runs in the active tab only after the operator asks to share this page.
(() => {
  if (location.origin !== "https://rutracker.org" || location.pathname !== "/forum/tracker.php") {
    return null;
  }
  const query = document.querySelector('input[name="nm"]')?.defaultValue.trim();
  if (!query) return null;
  const rows = [];
  for (const tr of document.querySelectorAll("#tor-tbl tr.tCenter.hl-tr")) {
    const link = tr.querySelector("a.tLink");
    const forum = tr.querySelector("a.gen.f");
    const number = selector => Number(tr.querySelector(selector)?.textContent.replace(/\s/g, "")) || 0;
    const topic = Number(link && new URL(link.href).searchParams.get("t"));
    const cell = tr.querySelector("td.tor-size");
    const size = cell?.textContent.match(/(\d+(?:[.,]\d+)?)\s*([KMGT]?)B\b/i);
    const bytes = number("td.tor-size u") || Number(cell?.getAttribute("data-ts_text")) ||
      (size && Math.round(Number(size[1].replace(",", ".")) *
        1024 ** " KMGT".indexOf(size[2].toUpperCase())));
    if (!topic || !bytes || !link.textContent.trim()) continue;
    rows.push({
      topic_id: topic,
      title: link.textContent.trim(),
      forum_id: Number(forum && new URL(forum.href).searchParams.get("f")) || null,
      forum_name: forum?.textContent.trim() || null,
      size_bytes: bytes,
      seeders: number("b.seedmed"),
      leechers: number("td.leechmed b"),
      downloads: number("td.number-format")
    });
    if (rows.length === 50) break;
  }
  return rows.length ? { query, rows } : null;
})();
