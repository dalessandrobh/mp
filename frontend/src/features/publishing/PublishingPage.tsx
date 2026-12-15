import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import { Pill } from "../../components/Badge";
import {
  decidePublishing,
  getPublishingQueue,
  type PublishStatus,
  type QueueItem,
} from "../../lib/api";
import { dateTime, money } from "../../lib/format";

// Pílula = ícone + rótulo: a cor sozinha não pode carregar o significado.
const STATUS: Record<PublishStatus, { label: string; tone: "neutral" | "warn" | "info" }> = {
  PENDING: { label: "◔ Pendente · aguarda você", tone: "warn" },
  APPROVED: { label: "✓ Aprovado", tone: "info" },
  REJECTED: { label: "✕ Rejeitado", tone: "neutral" },
  PUBLISHED: { label: "● Publicado", tone: "neutral" },
  BLOCKED: { label: "! Erro · barrado por risco", tone: "warn" },
  FAILED: { label: "! Erro · recusado pelo Pinterest", tone: "warn" },
  SHEET_ERROR: { label: "! Erro · a planilha marcou erro", tone: "warn" },
};

const FILTERS = [
  { key: "PENDING", label: "Aguardando" },
  { key: "OUT", label: "Fora dos critérios" },
  { key: "APPROVED", label: "Aprovados" },
  { key: "REJECTED", label: "Rejeitados" },
  { key: "DONE", label: "Já processados" },
  { key: "ALL", label: "Todos" },
] as const;
type FilterKey = (typeof FILTERS)[number]["key"];

const isDone = (status: PublishStatus) =>
  status === "PUBLISHED" || status === "BLOCKED" || status === "FAILED" || status === "SHEET_ERROR";

// "Aguardando" só mostra o que passa nos pisos (comissão, nota, preço, link); o resto fica em
// "Fora dos critérios", sem sumir: dá para rejeitar, mas não aprovar.
const matches = (filter: FilterKey, i: QueueItem) =>
  filter === "ALL"
    ? true
    : filter === "DONE"
      ? isDone(i.status)
      : filter === "PENDING"
        ? i.status === "PENDING" && i.eligible
        : filter === "OUT"
          ? i.status === "PENDING" && !i.eligible
          : i.status === filter;

// Só dá para decidir o que ainda não saiu e não foi barrado por risco.
const decidable = (i: QueueItem) =>
  !i.risk_blocked && (i.status === "PENDING" || i.status === "APPROVED" || i.status === "REJECTED");

export default function PublishingPage() {
  const queryClient = useQueryClient();
  const queue = useQuery({ queryKey: ["publishing-queue"], queryFn: getPublishingQueue });
  const [filter, setFilter] = useState<FilterKey>("PENDING");
  const [selected, setSelected] = useState<Set<number>>(new Set());

  const decide = useMutation({
    mutationFn: ({ ids, decision }: { ids: number[]; decision: "APPROVED" | "REJECTED" }) =>
      decidePublishing(ids, decision),
    onSuccess: () => {
      setSelected(new Set());
      return queryClient.invalidateQueries({ queryKey: ["publishing-queue"] });
    },
  });

  const items = queue.data?.items ?? [];
  const visible = useMemo(() => items.filter((i) => matches(filter, i)), [items, filter]);
  const selectable = visible.filter(decidable);
  const count = (key: FilterKey) => items.filter((i) => matches(key, i)).length;

  const toggle = (id: number) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const chosen = [...selected].filter((id) => selectable.some((i) => i.creative_id === id));
  const chosenItems = selectable.filter((i) => chosen.includes(i.creative_id));
  const canApprove = chosenItems.every((i) => i.eligible);
  const pool = chosenItems.length > 0 ? chosenItems : visible.filter((i) => i.status === "PENDING" && i.eligible);
  const values = pool.map((i) => Number(i.commission ?? 0));
  const sum = values.reduce((a, b) => a + b, 0);
  const mean = values.length ? sum / values.length : null;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold text-slate-100">Publicação</h1>
        <p className="text-sm text-slate-500">
          Pins propostos pelo MP. <strong className="text-slate-300">Só sai o que você aprovar.</strong>
        </p>
      </header>

      <p className="rounded border border-slate-700 bg-slate-900/50 p-3 text-sm text-slate-400">
        O Pinterest exige que cada pin seja escolhido por uma pessoa, então o MP não publica nada
        por conta própria. Aprovar marca o pin para sair na próxima rodada horária; rejeitar o tira
        da fila. Dá para mudar de ideia enquanto ele não saiu. Mostra os últimos{" "}
        {queue.data?.window_days ?? 3} dias. Produto barrado por risco de marca não pode ser
        aprovado: esse filtro vale mesmo para o que você aprovar.
      </p>

      {queue.data?.batch.warning && (
        <p role="alert" className="rounded border border-amber-700 bg-amber-950/40 p-3 text-sm text-amber-200">
          {queue.data.batch.warning}
        </p>
      )}
      <p className="text-sm text-slate-400">
        {chosenItems.length > 0 ? "Selecionados" : "Lote a decidir"}: {pool.length} pin(s) · comissão
        estimada somada <strong className="text-slate-200">{money(sum)}</strong> · média por pin{" "}
        <strong className="text-slate-200">{mean == null ? "—" : money(mean)}</strong>
      </p>

      {decide.error && (
        <p role="alert" className="text-sm text-amber-300">
          {decide.error.message}
        </p>
      )}

      <nav className="flex flex-wrap gap-2" aria-label="Filtro da fila">
        {FILTERS.map((f) => (
          <button
            key={f.key}
            onClick={() => {
              setFilter(f.key);
              setSelected(new Set());
            }}
            aria-pressed={filter === f.key}
            className={`rounded border px-3 py-1 text-sm ${
              filter === f.key
                ? "border-sky-700 bg-sky-950/40 text-sky-200"
                : "border-slate-700 text-slate-400 hover:bg-slate-800"
            }`}
          >
            {f.label} <span className="tabular-nums text-slate-500">{count(f.key)}</span>
          </button>
        ))}
      </nav>

      {selectable.length > 0 && (
        <div className="flex flex-wrap items-center gap-3 rounded border border-slate-800 bg-slate-900/50 p-3 text-sm">
          <label className="flex items-center gap-2 text-slate-300">
            <input
              type="checkbox"
              checked={chosen.length === selectable.length}
              onChange={(e) =>
                setSelected(e.target.checked ? new Set(selectable.map((i) => i.creative_id)) : new Set())
              }
            />
            Selecionar todos desta lista
          </label>
          <span className="text-slate-500">{chosen.length} selecionado(s)</span>
          <span className="ml-auto flex gap-2">
            <button
              disabled={chosen.length === 0 || decide.isPending}
              onClick={() => decide.mutate({ ids: chosen, decision: "REJECTED" })}
              className="rounded border border-slate-700 px-3 py-1 text-slate-300 hover:bg-slate-800 disabled:opacity-40"
            >
              Rejeitar selecionados
            </button>
            <button
              disabled={chosen.length === 0 || decide.isPending || !canApprove}
              title={canApprove ? undefined : "Há pin fora dos critérios na seleção: só dá para rejeitar"}
              onClick={() => decide.mutate({ ids: chosen, decision: "APPROVED" })}
              className="rounded bg-sky-700 px-3 py-1 font-medium text-white hover:bg-sky-600 disabled:opacity-40"
            >
              Aprovar selecionados
            </button>
          </span>
        </div>
      )}

      <section className="space-y-3">
        {queue.isLoading ? (
          <p className="p-6 text-center text-sm text-slate-500">Carregando…</p>
        ) : visible.length === 0 ? (
          <p className="rounded-lg border border-slate-800 bg-slate-900/50 p-6 text-center text-sm text-slate-500">
            {items.length === 0
              ? "Nada proposto ainda. Os pins aparecem aqui depois do pacote diário das 06:00."
              : "Nada nesta lista."}
          </p>
        ) : (
          visible.map((i) => {
            const status = STATUS[i.status];
            return (
              <article
                key={i.creative_id}
                className="flex gap-4 rounded-lg border border-slate-800 bg-slate-900/50 p-4"
              >
                {decidable(i) && (
                  <input
                    type="checkbox"
                    className="mt-1 shrink-0"
                    aria-label={`Selecionar ${i.title ?? `criativo ${i.creative_id}`}`}
                    checked={selected.has(i.creative_id)}
                    onChange={() => toggle(i.creative_id)}
                  />
                )}
                {i.image_url ? (
                  <img
                    src={i.image_url}
                    alt=""
                    loading="lazy"
                    referrerPolicy="no-referrer"
                    className="h-24 w-24 shrink-0 rounded object-cover"
                  />
                ) : (
                  <div className="flex h-24 w-24 shrink-0 items-center justify-center rounded border border-dashed border-slate-700 text-xs text-slate-600">
                    sem imagem
                  </div>
                )}
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Pill tone={status.tone}>{status.label}</Pill>
                    {i.risk_blocked && (
                      <Pill tone="warn">⊘ Risco de marca ({i.risk_reason})</Pill>
                    )}
                    <span className="text-xs text-slate-600">{dateTime(i.created_at)}</span>
                  </div>
                  {i.sheet_note && <p className="text-xs text-amber-300">Planilha: {i.sheet_note}.</p>}
                  {i.post_url && (
                    <a href={i.post_url} target="_blank" rel="noopener noreferrer" className="text-xs text-sky-400 underline">
                      Ver pin publicado
                    </a>
                  )}
                  <h2 className="truncate text-sm font-medium text-slate-100" title={i.title ?? ""}>
                    {i.title ?? `Produto ${i.product_id}`}
                  </h2>
                  <p className="text-xs text-slate-500">
                    Preço {money(i.price)} · comissão estimada{" "}
                    <strong className="text-slate-300">{i.commission ? money(i.commission) : "—"}</strong>
                    {i.priority && <span className="ml-1 text-emerald-300">· prioridade</span>}
                  </p>
                  {!i.eligible && (
                    <p className="text-xs text-amber-300">Fora dos critérios: {i.ineligible_reason}.</p>
                  )}
                  {i.possible_duplicate && (
                    <p className="text-xs text-amber-300">Possível duplicado: {i.possible_duplicate}.</p>
                  )}
                  {i.caption && (
                    <details className="text-sm text-slate-400">
                      <summary className="cursor-pointer text-slate-500">Ver legenda</summary>
                      <p className="mt-1 whitespace-pre-line">{i.caption}</p>
                    </details>
                  )}
                </div>
                {decidable(i) && (
                  <span className="flex shrink-0 flex-col gap-2">
                    <button
                      disabled={decide.isPending || i.status === "APPROVED"}
                      onClick={() => decide.mutate({ ids: [i.creative_id], decision: "APPROVED" })}
                      className="rounded bg-sky-700 px-3 py-1 text-xs font-medium text-white hover:bg-sky-600 disabled:opacity-40"
                    >
                      Aprovar
                    </button>
                    <button
                      disabled={decide.isPending || i.status === "REJECTED"}
                      onClick={() => decide.mutate({ ids: [i.creative_id], decision: "REJECTED" })}
                      className="rounded border border-slate-700 px-3 py-1 text-xs text-slate-300 hover:bg-slate-800 disabled:opacity-40"
                    >
                      Rejeitar
                    </button>
                  </span>
                )}
              </article>
            );
          })
        )}
      </section>
    </div>
  );
}
