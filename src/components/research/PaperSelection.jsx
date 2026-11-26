function PaperSelection({
  papers,
  selectedIds,
  onChange,
  minimumSelection = 1,
}) {
  const selected = new Set(selectedIds);
  const allSelected = papers.length > 0
    && papers.every((paper) => selected.has(paper.id));
  const missingSelectionCount = minimumSelection - selectedIds.length;
  const additionalUploadsNeeded = Math.max(
    0,
    missingSelectionCount - (papers.length - selectedIds.length)
  );

  function togglePaper(id) {
    onChange(
      selected.has(id)
        ? selectedIds.filter((selectedId) => selectedId !== id)
        : [...selectedIds, id]
    );
  }

  function selectAll() {
    onChange(papers.slice(0, 20).map((paper) => paper.id));
  }

  return (
    <section className="mb-6 border-y border-[#e1e7ec] bg-white p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-bold text-[#405369]">Choose papers to analyze</h2>
          <p className="mt-1 text-[11px] text-[#8997a6]">
            {minimumSelection > 1
              ? `Select at least ${minimumSelection} and up to 20 papers.`
              : "Select up to 20 papers."}{" "}
            Your selection is kept separate for this feature.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-[11px] font-semibold text-[#718397]">
            {selectedIds.length} selected
          </span>
          <button
            type="button"
            onClick={selectAll}
            disabled={!papers.length || allSelected}
            className="text-[11px] font-bold text-[#398798] disabled:text-[#aeb9c4]"
          >
            Select all
          </button>
          <button
            type="button"
            onClick={() => onChange([])}
            disabled={!selectedIds.length}
            className="text-[11px] font-bold text-[#718397] disabled:text-[#aeb9c4]"
          >
            Clear
          </button>
        </div>
      </div>

      {papers.length ? (
        <div className="grid max-h-64 gap-1 overflow-y-auto">
          {papers.map((paper) => {
            const checked = selected.has(paper.id);
            return (
              <label
                key={paper.id}
                className="flex cursor-pointer items-start gap-3 rounded px-2 py-2 hover:bg-[#f6f9fa]"
              >
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={!checked && selectedIds.length >= 20}
                  onChange={() => togglePaper(paper.id)}
                  className="mt-0.5 accent-[#398798]"
                />
                <span className="min-w-0">
                  <span className="block truncate text-xs font-semibold text-[#405369]">
                    {paper.title || paper.name || "Untitled paper"}
                  </span>
                  <span className="mt-0.5 block truncate text-[10px] text-[#8997a6]">
                    {paper.author || "Uploaded paper"}
                    {paper.year ? ` · ${paper.year}` : ""}
                  </span>
                </span>
              </label>
            );
          })}
        </div>
      ) : (
        <p className="py-4 text-center text-xs text-[#8997a6]">Upload papers to choose from your library.</p>
      )}
      {papers.length > 20 ? (
        <p className="mt-2 text-[10px] text-[#8997a6]">
          Select all chooses the first 20 papers. You can also choose any 20 individually.
        </p>
      ) : null}
      {papers.length > 0 && selectedIds.length < minimumSelection ? (
        <p className="mt-2 text-[11px] font-semibold text-[#9b5948]" role="status">
          {additionalUploadsNeeded
            ? `Upload ${additionalUploadsNeeded} more ${additionalUploadsNeeded === 1 ? "paper" : "papers"} to continue.`
            : `Select ${missingSelectionCount} more ${missingSelectionCount === 1 ? "paper" : "papers"} to continue.`}
        </p>
      ) : null}
    </section>
  );
}

export default PaperSelection;
