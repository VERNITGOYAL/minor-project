import { useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ClipboardCheck,
  FileText,
  LoaderCircle,
  Upload,
} from "lucide-react";
import { checkPaperFormat } from "../../services/paperService";

const MAX_FILE_SIZE = 50 * 1024 * 1024;

function Formats() {
  const inputRef = useRef(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const [activeFormat, setActiveFormat] = useState("");
  const [filename, setFilename] = useState("");

  async function checkFile(file) {
    setError("");
    setResult(null);

    if (!file) return;
    if (file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) {
      setError("Choose a PDF file.");
      return;
    }
    if (file.size > MAX_FILE_SIZE) {
      setError("File size cannot exceed 50 MB.");
      return;
    }

    setBusy(true);
    setFilename(file.name);
    try {
      const report = await checkPaperFormat(file);
      setResult(report);
      setActiveFormat(report.detected_format);
    } catch (checkError) {
      setError(checkError.message || "Unable to check this PDF.");
    } finally {
      setBusy(false);
    }
  }

  const selectedFormat = result?.formats.find(
    (format) => format.id === activeFormat
  );
  const passedChecks = selectedFormat?.checks.filter((check) => check.passed).length || 0;
  const attentionChecks = (selectedFormat?.checks.length || 0) - passedChecks;

  return (
    <section className="px-4 pb-10 sm:px-8 lg:px-12">
      <div className="mx-auto max-w-5xl py-8 sm:py-12">
        <div className="flex items-start gap-3">
          <div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-[#e8f4f7] text-[#398798]">
            <ClipboardCheck size={22} />
          </div>
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-[#173c5d] sm:text-3xl">
              Research paper formats
            </h1>
            <p className="mt-2 max-w-2xl text-sm leading-6 text-[#788598]">
              Check your PDF against common IEEE, ACM, APA, MLA, Chicago, and
              Harvard conventions. See the closest match and practical
              formatting checks.
            </p>
          </div>
        </div>

        <div
          className={`mt-7 rounded-xl border-2 border-dashed p-7 text-center sm:p-10 ${
            dragging
              ? "border-[#398798] bg-[#edf6fa]"
              : "border-[#d5e0e5] bg-white"
          }`}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            void checkFile(event.dataTransfer.files[0]);
          }}
        >
          <div className="mx-auto grid h-14 w-14 place-items-center rounded-full bg-[#e8f4f7] text-[#398798]">
            {busy ? <LoaderCircle size={27} className="animate-spin" /> : <Upload size={27} />}
          </div>
          <h2 className="mt-4 text-base font-bold text-[#233044]">
            {busy ? "Checking your paper..." : "Drop a research paper PDF here"}
          </h2>
          <p className="my-2 text-xs text-[#9aa7b6]">or</p>
          <button
            type="button"
            disabled={busy}
            className="rounded-md bg-[#173c5d] px-6 py-2.5 text-xs font-bold text-white disabled:opacity-60"
            onClick={() => inputRef.current?.click()}
          >
            Choose PDF
          </button>
          <input
            ref={inputRef}
            className="sr-only"
            type="file"
            accept="application/pdf,.pdf"
            onChange={(event) => {
              void checkFile(event.target.files[0]);
              event.target.value = "";
            }}
          />
          <p className="mt-5 text-[10px] text-[#9aa7b6]">
            PDF only · Max 50 MB · Your file is checked without being saved to your library
          </p>
        </div>

        {error ? (
          <div
            className="mt-4 flex items-start gap-2 rounded-lg border border-[#f0d5d7] bg-[#fff5f5] p-3 text-xs text-[#9d424c]"
            role="alert"
          >
            <AlertCircle size={16} className="mt-0.5 shrink-0" />
            <p>{error}</p>
          </div>
        ) : null}

        {result ? (
          <div className="mt-8">
            <div className="flex flex-col justify-between gap-3 border-y border-[#d7e8f0] bg-[#edf6fa] p-5 sm:flex-row sm:items-center">
              <div className="flex items-start gap-3">
                <FileText size={19} className="mt-0.5 shrink-0 text-[#398798]" />
                <div>
                  <p className="text-sm font-bold text-[#173c5d]">{filename}</p>
                  <p className="mt-1 text-xs text-[#536f7d]">
                    Closest match: {result.detected_name} · {result.confidence} confidence ·{" "}
                    {result.page_count} {result.page_count === 1 ? "page" : "pages"}
                  </p>
                </div>
              </div>
              <p className="text-xs leading-5 text-[#536f7d]">
                This is an automated estimate, not publisher-template certification.
              </p>
            </div>

            <div className="mt-6">
              <h2 className="text-base font-bold text-[#233044]">Compare format checks</h2>
              <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {result.formats.map((format) => (
                  <button
                    key={format.id}
                    type="button"
                    aria-pressed={activeFormat === format.id}
                    onClick={() => setActiveFormat(format.id)}
                    className={`flex items-center justify-between border p-3 text-left transition-colors ${
                      activeFormat === format.id
                        ? "border-[#398798] bg-[#edf6fa]"
                        : "border-[#e1e7ec] bg-white hover:border-[#9fc6cf]"
                    }`}
                  >
                    <span className="text-sm font-bold text-[#233044]">{format.name}</span>
                    <span className="text-sm font-extrabold text-[#398798]">{format.score}%</span>
                  </button>
                ))}
              </div>
            </div>

            {selectedFormat ? (
              <div className="mt-6 border border-[#e1e7ec] bg-white">
                <div className="flex items-center justify-between border-b border-[#e1e7ec] px-4 py-3">
                  <div>
                    <h3 className="text-sm font-bold text-[#233044]">
                      {selectedFormat.name} checklist
                    </h3>
                    <p className="mt-1 text-xs text-[#8997a6]">
                      {passedChecks} passed · {attentionChecks} need attention
                    </p>
                  </div>
                  <span className="text-lg font-extrabold text-[#398798]">
                    {selectedFormat.score}%
                  </span>
                </div>
                <ul className="divide-y divide-[#edf0f2]">
                  {selectedFormat.checks.map((check) => (
                    <li key={check.name} className="flex items-start gap-3 px-4 py-3">
                      {check.passed ? <CheckCircle2
                        size={17}
                        className="mt-0.5 shrink-0 text-[#398798]"
                      /> : <AlertCircle
                        size={17}
                        className="mt-0.5 shrink-0 text-[#c65b5b]"
                      />}
                      <div>
                        <p className="text-xs font-bold text-[#405369]">{check.name}</p>
                        <p className="mt-1 text-xs leading-5 text-[#788598]">{check.detail}</p>
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            <p className="mt-4 text-xs leading-5 text-[#8997a6]">
              Checks are based on extractable PDF text and page geometry. Publisher
              templates vary, and scanned PDFs need OCR. This checker does not
              change or download a reformatted copy of your paper.
            </p>
          </div>
        ) : null}
      </div>
    </section>
  );
}

export default Formats;
