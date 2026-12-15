import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  addPaidItems,
  closePaidRound,
  createPaidRound,
  decidePaidItem,
  getPaidCandidates,
  getPaidLearning,
  getPaidReplacement,
  getPaidRound,
  getPaidRounds,
  putPaidDaily,
  putPaidFlags,
  type PaidCandidate,
  type PaidItem,
} from "../../lib/api";
import { MISSING, integer, money, roiPct } from "../../lib/format";

const REC_STYLE: Record<string, string> = {
  ESCALA: "bg-emerald-900/50 text-emerald-100",
  FICA: "bg-emerald-900/30 text-emerald-200",
  SAI: "bg-red-900/40 text-red-100",
  TROCAR: "bg-amber-900/40 text-amber-100",
  AGUARDAR: "bg-slate-800 text-slate-300",
};
const DECISIONS = [
  ["FICA", "Fica"],
  ["SAI", "Sai"],
  ["ESCALA", "Escala"],
  ["TROCA", "Trocar"],
] as const;
const today = () => new Date().toISOString().slice(0, 10);

function Candidates({ onAdd, roundId }: { onAdd: (ids: number[]) => void; roundId: number | null }) {
  const q = useQuery({ queryKey: ["paid-candidates"], queryFn: getPaidCandidates });
  const [picked, setPicked] = useState<number[]>([]);
  if (q.isLoading) return <p className="text-sm text-slate-400">Carregando fila…</p>;
  if (q.isError) return <p role="alert" className="text-sm text-red-300">{(q.error as Error).message}</p>;
  const rows = q.data?.candidates ?? [];
  return (
    <section className="space-y-3">
      <h2 className="font-medium text-slate-100">Fila de candidatos (top {rows.length})</h2>
      <p className="text-xs text-slate-400">
        Todos com comissão estimada de R$ 5,00 ou mais, nota 4,7+ e link de anúncio. Estoque a
        Shopee não informa: confira no anúncio. Fora da fila: em teste {q.data?.excluded.em_teste_ativo},
        reprovados há menos de 30 dias {q.data?.excluded.reprovado_recente}, sem link{" "}
        {q.data?.excluded.sem_link_de_afiliado}.
      </p>
      {rows.length === 0 && (
        <p className="rounded bg-amber-900/40 p-3 text-sm text-amber-100">
          Ninguém passa nos critérios hoje. Não afrouxei nada.
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs text-slate-200">
          <thead className="text-slate-400">
            <tr>
              <th />
              <th>Produto</th>
              <th>Preço</th>
              <th>Nota</th>
              <th>Vendidos</th>
              <th>Comissão</th>
              <th>Score</th>
              <th>Link (anúncio)</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((c: PaidCandidate) => (
              <tr key={c.product_id} className="border-t border-slate-800 align-top">
                <td>
                  <input
                    type="checkbox"
                    checked={picked.includes(c.product_id)}
                    onChange={(e) =>
                      setPicked((p) => (e.target.checked ? [...p, c.product_id] : p.filter((x) => x !== c.product_id)))
                    }
                  />
                </td>
                <td className="max-w-xs py-1">
                  <div className="flex gap-2">
                    {c.image_url && <img src={c.image_url} alt="" className="h-10 w-10 rounded object-cover" />}
                    <div>
                      <div>{c.title}</div>
                      <div className="text-slate-500">
                        {c.category}
                        {c.discount_pct != null && ` · desconto ${c.discount_pct}%`}
                        {!c.in_price_range && " · fora de R$ 60–400"}
                      </div>
                    </div>
                  </div>
                </td>
                <td>{money(c.price)}</td>
                <td>{c.rating ?? MISSING}</td>
                <td>{integer(c.sales_volume)}</td>
                <td>
                  <strong>{money(c.commission)}</strong> ({c.commission_pct}%)
                  {c.priority && <span className="ml-1 text-emerald-300">prioridade</span>}
                </td>
                <td title={c.learning_note ?? ""}>
                  {c.score.toFixed(3)}
                  {c.learning_adjust !== 0 && ` (${c.learning_adjust > 0 ? "+" : ""}${c.learning_adjust})`}
                </td>
                <td>
                  <button
                    type="button"
                    className="underline"
                    onClick={() => navigator.clipboard?.writeText(c.affiliate_url)}
                  >
                    copiar
                  </button>
                  <div className="max-w-[10rem] truncate text-slate-500">{c.affiliate_url}</div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <button
        type="button"
        disabled={!picked.length || roundId == null}
        onClick={() => {
          onAdd(picked);
          setPicked([]);
        }}
        className="rounded bg-slate-200 px-4 py-2 text-sm font-medium text-slate-900 disabled:opacity-50"
      >
        {roundId == null ? "Crie ou escolha uma rodada" : `Adicionar ${picked.length} à rodada`}
      </button>
    </section>
  );
}

function ItemCard({ item, open, refresh }: { item: PaidItem; open: boolean; refresh: () => void }) {
  const [day, setDay] = useState(today());
  const [imp, setImp] = useState("");
  const [spend, setSpend] = useState("");
  const [clicks, setClicks] = useState("");
  const [sales, setSales] = useState("");
  const [real, setReal] = useState("");
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: () =>
      putPaidDaily(item.item_id, {
        day,
        impressions: Number(imp || 0),
        spend: Number((spend || "0").replace(",", ".")),
        clicks: Number(clicks || 0),
        sales: Number(sales || 0),
        real_commission: real ? Number(real.replace(",", ".")) : null,
      }),
    onSuccess: refresh,
  });
  const flag = useMutation({
    mutationFn: (b: { out_of_stock?: boolean; price_increased?: boolean }) => putPaidFlags(item.item_id, b),
    onSuccess: refresh,
  });
  const decide = useMutation({
    mutationFn: (d: string) => decidePaidItem(item.item_id, d, reason),
    onSuccess: refresh,
  });
  const r = item.recommendation;
  const input = "w-24 rounded border border-slate-600 bg-slate-900 p-1 text-xs text-slate-100";
  return (
    <div className="space-y-2 rounded border border-slate-700 p-3 text-sm text-slate-200">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <strong>{item.title}</strong>
        <span className={`rounded px-2 py-0.5 text-xs ${REC_STYLE[r.code] ?? ""}`}>Recomendo: {r.label}</span>
      </div>
      <p className="text-xs text-slate-400">{r.reason}</p>
      <p className="text-xs">
        Comissão est. {money(item.est_commission)} · {integer(item.impressions)} impr. · {item.clicks} cliques ·
        gasto {money(item.spend)} · custo/clique {item.cpc ? money(item.cpc) : MISSING} · conversão necessária{" "}
        {item.breakeven_cvr ? roiPct(item.breakeven_cvr) : MISSING} · {item.sales} venda(s) · comissão real{" "}
        {item.real_commission ? money(item.real_commission) : "sem dado"} · ROI {item.roi ? roiPct(item.roi) : "sem dado"} ·{" "}
        {item.days} dia(s)
      </p>
      <p className="text-xs">
        Decisão do dono:{" "}
        <strong>{item.owner_decision ? `${item.owner_decision} (${item.decision_reason})` : "pendente"}</strong>
      </p>
      {open && (
        <>
          <div className="flex flex-wrap items-end gap-2">
            <label className="text-xs">Dia<input type="date" value={day} onChange={(e) => setDay(e.target.value)} className={input} /></label>
            <label className="text-xs">Impressões<input value={imp} onChange={(e) => setImp(e.target.value)} className={input} /></label>
            <label className="text-xs">Gasto R$<input value={spend} onChange={(e) => setSpend(e.target.value)} className={input} /></label>
            <label className="text-xs">Cliques<input value={clicks} onChange={(e) => setClicks(e.target.value)} className={input} /></label>
            <label className="text-xs">Vendas<input value={sales} onChange={(e) => setSales(e.target.value)} className={input} /></label>
            <label className="text-xs">Comissão real R$<input value={real} onChange={(e) => setReal(e.target.value)} className={input} /></label>
            <button type="button" disabled={save.isPending} onClick={() => save.mutate()} className="rounded border border-slate-600 px-3 py-1 text-xs">
              Lançar dia
            </button>
          </div>
          {save.isError && <p role="alert" className="text-xs text-red-300">{(save.error as Error).message}</p>}
          <div className="flex flex-wrap gap-4 text-xs">
            <label><input type="checkbox" checked={item.out_of_stock} onChange={(e) => flag.mutate({ out_of_stock: e.target.checked })} /> esgotou</label>
            <label><input type="checkbox" checked={item.price_increased} onChange={(e) => flag.mutate({ price_increased: e.target.checked })} /> preço subiu</label>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input placeholder="Motivo da decisão" value={reason} onChange={(e) => setReason(e.target.value)} className="min-w-[14rem] flex-1 rounded border border-slate-600 bg-slate-900 p-1 text-xs text-slate-100" />
            {DECISIONS.map(([code, label]) => (
              <button key={code} type="button" disabled={!reason.trim() || decide.isPending} onClick={() => decide.mutate(code)} className="rounded border border-slate-600 px-3 py-1 text-xs disabled:opacity-50">
                {label}
              </button>
            ))}
          </div>
          {decide.isError && <p role="alert" className="text-xs text-red-300">{(decide.error as Error).message}</p>}
        </>
      )}
    </div>
  );
}

export default function PaidTestsPage() {
  const qc = useQueryClient();
  const rounds = useQuery({ queryKey: ["paid-rounds"], queryFn: getPaidRounds });
  const [selected, setSelected] = useState<number | null>(null);
  const roundId = selected ?? rounds.data?.rounds[0]?.id ?? null;
  const round = useQuery({
    queryKey: ["paid-round", roundId],
    queryFn: () => getPaidRound(roundId as number),
    enabled: roundId != null,
  });
  const learning = useQuery({ queryKey: ["paid-learning"], queryFn: getPaidLearning });
  const [name, setName] = useState("");
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["paid-round"] });
    qc.invalidateQueries({ queryKey: ["paid-rounds"] });
    qc.invalidateQueries({ queryKey: ["paid-candidates"] });
    qc.invalidateQueries({ queryKey: ["paid-learning"] });
    qc.invalidateQueries({ queryKey: ["earnings"] });
  };
  const create = useMutation({
    mutationFn: () => createPaidRound(name, today()),
    onSuccess: (r) => {
      setSelected(r.id);
      setName("");
      refresh();
    },
  });
  const add = useMutation({ mutationFn: (ids: number[]) => addPaidItems(roundId as number, ids), onSuccess: refresh });
  const close = useMutation({ mutationFn: () => closePaidRound(roundId as number), onSuccess: refresh });
  const repl = useMutation({ mutationFn: () => getPaidReplacement(roundId as number) });
  const open = round.data?.status === "OPEN";

  return (
    <div className="max-w-5xl space-y-8">
      <header>
        <h1 className="text-lg font-semibold text-slate-100">Testes pagos</h1>
        <p className="mt-1 text-sm text-slate-400">
          Esteira de teste da campanha paga. O MP calcula e recomenda; nada é gasto, aprovado ou
          ativado sozinho. Quem decide é você, e cada decisão fica registrada com o motivo.
        </p>
      </header>

      <section className="space-y-3">
        <h2 className="font-medium text-slate-100">Rodada</h2>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={roundId ?? ""}
            onChange={(e) => setSelected(Number(e.target.value))}
            className="rounded border border-slate-600 bg-slate-900 p-2 text-sm text-slate-100"
          >
            {(rounds.data?.rounds ?? []).map((r) => (
              <option key={r.id} value={r.id}>
                {r.name} ({r.status === "OPEN" ? "aberta" : "fechada"})
              </option>
            ))}
          </select>
          <input placeholder="Nome da nova rodada" value={name} onChange={(e) => setName(e.target.value)} className="rounded border border-slate-600 bg-slate-900 p-2 text-sm text-slate-100" />
          <button type="button" disabled={!name.trim() || create.isPending} onClick={() => create.mutate()} className="rounded border border-slate-600 px-3 py-2 text-sm disabled:opacity-50">
            Criar rodada
          </button>
        </div>
        {[create, add, close, repl].map((m, i) =>
          m.isError ? <p key={i} role="alert" className="text-sm text-red-300">{(m.error as Error).message}</p> : null,
        )}
        <div className="space-y-3">
          {(round.data?.items ?? []).map((i) => (
            <ItemCard key={i.item_id} item={i} open={open && i.status === "ACTIVE"} refresh={refresh} />
          ))}
        </div>
        {roundId != null && open && (
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={() => repl.mutate()} className="rounded border border-slate-600 px-3 py-2 text-sm">
              Ver reposição
            </button>
            <button type="button" disabled={close.isPending} onClick={() => close.mutate()} className="rounded border border-slate-600 px-3 py-2 text-sm">
              Fechar rodada
            </button>
          </div>
        )}
        {repl.data && (
          <div className="rounded bg-slate-800 p-3 text-sm text-slate-200">
            Faltam {repl.data.needed} para completar a rodada. Próximos da fila (sem repetir quem saiu):
            <ul className="mt-1 list-disc pl-5 text-xs">
              {repl.data.proposed.map((c) => (
                <li key={c.product_id}>{c.title} — {money(c.commission)}</li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <Candidates roundId={open ? roundId : null} onAdd={(ids) => add.mutate(ids)} />

      <section className="space-y-2">
        <h2 className="font-medium text-slate-100">Aprendizado por categoria</h2>
        {(learning.data?.categories ?? []).length === 0 && (
          <p className="text-sm text-slate-400">Sem histórico ainda: lance os números dos testes.</p>
        )}
        <ul className="space-y-1 text-xs text-slate-200">
          {(learning.data?.categories ?? []).map((c) => (
            <li key={c.category}>
              <strong>{c.category}</strong>: {c.items} produto(s), {c.clicks} cliques, gasto {money(c.spend)},{" "}
              {c.sales} venda(s), comissão real {money(c.real_commission)}, ROI {c.roi ? roiPct(c.roi) : "sem dado"} — {c.note}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
