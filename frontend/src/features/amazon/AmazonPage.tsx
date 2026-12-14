import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { sendAmazonPins, type AmazonPinsResult } from "../../lib/api";

const EXAMPLE =
  "B0XXXXXXXX | Organizador de gavetas ajustável | Casa e Organização | Cabe em qualquer gaveta";

export default function AmazonPage() {
  const [text, setText] = useState("");
  const [result, setResult] = useState<AmazonPinsResult | null>(null);
  const [wrote, setWrote] = useState(false);

  const run = useMutation({
    mutationFn: (write: boolean) => sendAmazonPins(text, write),
    onSuccess: (data, write) => {
      setResult(data);
      setWrote(write);
    },
  });

  return (
    <div className="max-w-3xl space-y-6">
      <header>
        <h1 className="text-lg font-semibold text-slate-100">Pins da Amazon</h1>
        <p className="mt-1 text-sm text-slate-400">
          Uma linha por produto: <code>ASIN ou link | título | quadro | frase (opcional)</code>. O
          MP monta o link com a sua tag, escreve a descrição com a divulgação da Amazon (sem preço)
          e grava na aba <strong>Amazon</strong> da planilha, com Status Pendente. A imagem você
          anexa ao criar o pin.
        </p>
      </header>

      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={EXAMPLE}
        rows={8}
        className="w-full rounded border border-slate-600 bg-slate-900 p-3 text-sm text-slate-100"
      />

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={!text.trim() || run.isPending}
          onClick={() => run.mutate(false)}
          className="rounded border border-slate-600 px-4 py-2 text-sm text-slate-200 disabled:opacity-50"
        >
          Pré-visualizar
        </button>
        <button
          type="button"
          disabled={!text.trim() || run.isPending}
          onClick={() => run.mutate(true)}
          className="rounded bg-slate-200 px-4 py-2 text-sm font-medium text-slate-900 disabled:opacity-50"
        >
          {run.isPending ? "Enviando…" : "Gravar na planilha"}
        </button>
      </div>

      {run.isError && (
        <p role="alert" className="rounded bg-amber-900/40 p-3 text-sm text-amber-100">
          {(run.error as Error).message}
        </p>
      )}

      {result && (
        <section className="space-y-4">
          {wrote && (
            <p className="rounded bg-slate-800 p-3 text-sm text-slate-100">
              {result.written} linha(s) gravada(s) na planilha
              {result.duplicates > 0 && `, ${result.duplicates} repetida(s) dos últimos 30 dias ignorada(s)`}.
            </p>
          )}
          {result.sheet_error && (
            <p role="alert" className="rounded bg-red-900/40 p-3 text-sm text-red-100">
              Planilha: {result.sheet_error}
            </p>
          )}
          {result.errors.length > 0 && (
            <ul role="alert" className="space-y-1 rounded bg-amber-900/40 p-3 text-sm text-amber-100">
              {result.errors.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          )}
          <ul className="space-y-3">
            {result.preview.map((p) => (
              <li key={p.link} className="space-y-1 rounded border border-slate-700 p-3 text-sm">
                <div className="font-medium text-slate-100">{p.title}</div>
                <div className="text-xs text-slate-400">Quadro: {p.board}</div>
                <div className="select-all break-all text-xs text-slate-300">{p.link}</div>
                <div className="select-all whitespace-pre-wrap break-words text-xs text-slate-400">
                  {p.description}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
