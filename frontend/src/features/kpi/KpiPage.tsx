import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  getKpiWeekly,
  importShopeeReport,
  type KpiWeek,
  type ShopeeReportResult,
} from "../../lib/api";
import { MISSING, integer, money, shortDate } from "../../lib/format";

const pct = (v: number | null) => (v === null ? MISSING : `${(v * 100).toFixed(2).replace(".", ",")}%`);
const clicks = (v: number | null) => (v === null ? MISSING : integer(v));

const SAMPLE = "data,sub_id,cliques,pedidos,comissao\n";

function ImportForm({ onDone }: { onDone: () => void }) {
  const [text, setText] = useState("");
  const [result, setResult] = useState<ShopeeReportResult | null>(null);
  const run = useMutation({
    mutationFn: (dry: boolean) => importShopeeReport(text, dry),
    onSuccess: (r) => {
      setResult(r);
      if (!r.dry_run) {
        setText("");
        onDone();
      }
    },
  });
  const onFile = async (file: File | undefined) => {
    if (file) setText(await file.text());
  };
  return (
    <details className="rounded border border-slate-700 p-3 text-sm text-slate-200">
      <summary className="cursor-pointer font-medium">Importar relatório da Shopee (a cada 3 dias)</summary>
      <p className="mt-2 text-xs text-slate-400">
        Colunas: <code>data,sub_id,cliques,pedidos,comissao</code>. Data em AAAA-MM-DD ou DD/MM/AAAA; sub_id
        vazio = linha agregada do dia; comissão em reais. Reenviar o mesmo dia substitui, não soma em dobro.
      </p>
      <input
        type="file"
        accept=".csv,text/csv,text/plain"
        className="mt-2 text-xs"
        onChange={(e) => void onFile(e.target.files?.[0])}
      />
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={SAMPLE}
        rows={6}
        className="mt-2 w-full rounded border border-slate-600 bg-slate-900 p-2 font-mono text-xs text-slate-100"
      />
      <div className="mt-2 flex gap-2">
        <button
          disabled={!text.trim() || run.isPending}
          onClick={() => run.mutate(true)}
          className="rounded bg-slate-700 px-3 py-1 text-xs disabled:opacity-40"
        >
          Conferir sem gravar
        </button>
        <button
          disabled={!text.trim() || run.isPending}
          onClick={() => run.mutate(false)}
          className="rounded bg-emerald-700 px-3 py-1 text-xs disabled:opacity-40"
        >
          Importar
        </button>
      </div>
      {run.isError && <p className="mt-2 text-xs text-red-300">{(run.error as Error).message}</p>}
      {result && (
        <div className="mt-2 text-xs text-slate-300">
          <p>
            {result.dry_run ? "Conferência (nada gravado)" : "Importado"}: {result.rows} linhas
            {result.first_day && ` de ${shortDate(result.first_day)} a ${shortDate(result.last_day ?? result.first_day)}`}
            ; novas {result.inserted}, substituídas {result.updated}; {integer(result.clicks)} cliques,{" "}
            {integer(result.orders)} pedidos, {money(result.commission)}.
          </p>
          {result.unattributed_rows > 0 && (
            <p className="text-amber-300">
              {result.unattributed_rows} linha(s) sem sub_id nosso: entram em “Sem canal”.
            </p>
          )}
          {result.errors.map((e) => (
            <p key={e} className="text-red-300">
              {e}
            </p>
          ))}
        </div>
      )}
    </details>
  );
}

function WeekRow({ week }: { week: KpiWeek }) {
  return (
    <details className="rounded border border-slate-800 bg-slate-900/40">
      <summary className="grid cursor-pointer grid-cols-5 gap-2 p-2 text-sm text-slate-200">
        <span>Semana de {shortDate(week.week_start)}</span>
        <span>{clicks(week.exit_clicks)} cliques</span>
        <span>{week.orders === null ? MISSING : integer(week.orders)} pedidos</span>
        <span>conv. {pct(week.conversion)}</span>
        <span>{week.commission === null ? MISSING : money(week.commission)}</span>
      </summary>
      {week.channels.length === 0 ? (
        <p className="p-2 text-xs text-slate-500">Sem dado nesta semana.</p>
      ) : (
        <table className="w-full text-xs text-slate-300">
          <thead className="text-left text-slate-500">
            <tr>
              <th className="p-2">Canal</th>
              <th>Cliques de saída</th>
              <th>MP mediu</th>
              <th>Relatório</th>
              <th>Pedidos</th>
              <th>Comissão</th>
            </tr>
          </thead>
          <tbody>
            {week.channels.map((c) => (
              <tr key={c.channel} className="border-t border-slate-800">
                <td className="p-2">{c.label}</td>
                <td>{clicks(c.exit_clicks)}</td>
                <td>{clicks(c.mp_clicks)}</td>
                <td>{clicks(c.report_clicks)}</td>
                <td>{c.orders === null ? MISSING : integer(c.orders)}</td>
                <td>{c.commission === null ? MISSING : money(c.commission)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </details>
  );
}

export default function KpiPage() {
  const queryClient = useQueryClient();
  const kpi = useQuery({ queryKey: ["kpi-weekly"], queryFn: () => getKpiWeekly(8) });
  const data = kpi.data;
  return (
    <div className="space-y-4">
      <h1 className="text-lg font-semibold text-slate-100">KPI semanal</h1>
      <p className="text-xs text-slate-400">
        Cliques de saída por canal por semana. Hub: o MP mede. Pinterest, Facebook e Instagram: vêm do
        relatório da Shopee, importado a cada 3 dias. “—” é sem dado, nunca zero.
      </p>
      {kpi.isError && <p className="text-sm text-red-300">Não consegui carregar o KPI.</p>}
      {data && (
        <>
          <div className="rounded border border-slate-700 p-3 text-sm text-slate-200">
            <div>
              Última semana com dado: <b>{clicks(data.latest_exit_clicks)}</b> cliques. Próximo degrau da
              escada: <b>{integer(data.next_step)}</b>
              {data.pct_of_next_step !== null && ` (${String(data.pct_of_next_step).replace(".", ",")}% do caminho)`}.
            </div>
            <div className="mt-1 text-xs text-slate-400">
              Escada: {data.ladder.map((s) => integer(s)).join(" → ")} cliques por semana. Último relatório
              importado: {data.last_report_day ? shortDate(data.last_report_day) : "nenhum ainda"}.
            </div>
          </div>
          <div className="space-y-2">
            {[...data.weeks].reverse().map((w) => (
              <WeekRow key={w.week_start} week={w} />
            ))}
          </div>
        </>
      )}
      <ImportForm onDone={() => void queryClient.invalidateQueries({ queryKey: ["kpi-weekly"] })} />
    </div>
  );
}
