import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import ColumnChart from "../../components/ColumnChart";
import LineChart from "../../components/LineChart";
import Stat from "../../components/Stat";
import { SettlementLabel } from "../../components/Badge";
import {
  getDaily,
  getEarnings,
  getSummary,
  type DailyRow,
  type EarningsDay,
  type Settlement,
} from "../../lib/api";
import { MISSING, integer, money, num, roiPct, shortDate } from "../../lib/format";
import { PaidFinance } from "../paidtests/PaidTestsPage";

const RANGES = [7, 30, 90] as const;
const SETTLEMENT_RANK: Record<Settlement, number> = { PROVISIONAL: 0, PARTIAL: 1, SETTLED: 2 };

type Day = {
  date: string;
  spend: number | null;
  revenue: number | null;
  roi: number | null;
  settlement: Settlement;
};

// Soma por dia. Cada métrica soma só as linhas em que ELA foi medida; sem nenhuma linha
// medida o dia fica null (buraco no gráfico), nunca 0. O ROI só entra com custo E receita
// medidos na mesma linha, senão compararia receita de um produto com custo de outro.
function aggregate(rows: DailyRow[]): Day[] {
  const byDate = new Map<string, DailyRow[]>();
  rows.forEach((r) => byDate.set(r.metric_date, [...(byDate.get(r.metric_date) ?? []), r]));

  return [...byDate.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([date, list]) => {
      const sum = (pick: (r: DailyRow) => number | null, ok: (r: DailyRow) => boolean) => {
        const used = list.filter(ok).map(pick).filter((v): v is number => v !== null);
        return used.length ? used.reduce((a, b) => a + b, 0) : null;
      };
      const measured = list.filter((r) => r.cost_data_available && r.revenue_data_available);
      const spendM = measured.reduce((a, r) => a + (num(r.ad_spend) ?? 0), 0);
      const revM = measured.reduce((a, r) => a + (num(r.revenue) ?? 0), 0);

      return {
        date,
        spend: sum((r) => num(r.ad_spend), (r) => r.cost_data_available),
        revenue: sum((r) => num(r.revenue), (r) => r.revenue_data_available),
        roi: measured.length && spendM > 0 ? (revM - spendM) / spendM : null,
        settlement: list.reduce<Settlement>(
          (acc, r) => (SETTLEMENT_RANK[r.settlement] < SETTLEMENT_RANK[acc] ? r.settlement : acc),
          "SETTLED",
        ),
      };
    });
}

export default function FinancialPage() {
  const [days, setDays] = useState<(typeof RANGES)[number]>(30);
  const [asTable, setAsTable] = useState(false);

  const summary = useQuery({ queryKey: ["summary", days], queryFn: () => getSummary(days) });
  const daily = useQuery({
    queryKey: ["daily", days],
    queryFn: () => getDaily(days),
    placeholderData: (previous) => previous, // refetch mantém o quadro, sem pular o layout
  });

  const earnings = useQuery({ queryKey: ["earnings", days], queryFn: () => getEarnings(days) });

  const series = useMemo(() => aggregate(daily.data?.items ?? []), [daily.data]);
  const dates = series.map((d) => d.date);

  // Sem linha de métrica de anúncio no período = sem dado, nunca R$ 0,00.
  const noAdData = !summary.data || summary.data.rows === 0;
  const coveredDays = (earnings.data?.items ?? []).filter((r) => r.covered);
  const realCommission = coveredDays.length
    ? coveredDays.reduce((a, r) => a + (num(r.commission_estimated) ?? 0), 0)
    : null;
  const realOrders = coveredDays.reduce((a, r) => a + (r.orders ?? 0), 0);

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Financeiro</h1>
          <p className="text-sm text-slate-500">Comissão real importada da Shopee. Sem dado aparece como &quot;sem dado&quot;, nunca como R$ 0,00.</p>
        </div>
        <div role="group" aria-label="Período" className="flex overflow-hidden rounded border border-slate-700">
          {RANGES.map((r) => (
            <button
              key={r}
              onClick={() => setDays(r)}
              aria-pressed={days === r}
              className={`px-3 py-1.5 text-sm transition ${
                days === r ? "bg-slate-700 text-slate-100" : "text-slate-400 hover:bg-slate-800"
              }`}
            >
              {r} dias
            </button>
          ))}
        </div>
      </header>

      {summary.error && <ErrorBox what="o resumo financeiro" />}

      <section className="grid gap-3 lg:grid-cols-4">
        <div className="lg:col-span-2 lg:row-span-2 [&>div]:h-full">
          <Stat
            hero
            label={`Comissão real da Shopee — ${days} dias`}
            value={realCommission === null ? "sem dado" : money(realCommission)}
            hint={
              realCommission === null
                ? "Nenhum sync do relatório de conversões cobriu o período. Isso não é R$ 0,00."
                : `${realOrders} pedido(s) no relatório de conversões da Shopee (estimada; a liquidada é a final)`
            }
          />
        </div>
        <Stat
          label="Gasto em anúncios"
          value={noAdData ? "sem dado" : money(summary.data?.ad_spend)}
          hint={noAdData ? "Shopee é orgânica; o pago do Pinterest está parado" : undefined}
        />
        <Stat
          label="ROI de anúncios"
          value={noAdData ? "sem dado" : roiPct(summary.data?.roi)}
          hint={
            noAdData
              ? "Sem anúncio medido no período"
              : summary.data?.roi == null
                ? "Sem dias com custo e receita medidos ao mesmo tempo"
                : `${summary.data.measured_rows} de ${summary.data.rows} linhas com custo e receita medidos`
          }
        />
      </section>

      <PaidFinance />
      <EarningsTable rows={earnings.data?.items ?? []} failed={earnings.isError} />

      <section className="rounded-lg border border-slate-800 bg-[var(--chart-surface)] p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-200">Comissão e gasto por dia</h2>
            <p className="text-xs text-slate-500">
              Dia sem dado fica em branco — não é R$ 0. Faixa clara = ainda estimado (não liquidado).
            </p>
          </div>
          <div className="flex items-center gap-4 text-xs text-slate-400">
            <Key color="var(--series-1)" label="Comissão" />
            <Key color="var(--series-2)" label="Gasto" />
            <button
              onClick={() => setAsTable((v) => !v)}
              className="rounded border border-slate-700 px-2 py-1 text-slate-300 hover:bg-slate-800"
            >
              {asTable ? "Ver gráfico" : "Ver como tabela"}
            </button>
          </div>
        </div>

        <div className={daily.isFetching ? "opacity-60 transition" : "transition"}>
          {daily.isLoading ? (
            <p className="py-10 text-center text-sm text-slate-500">Carregando…</p>
          ) : series.length === 0 ? (
            <Empty />
          ) : asTable ? (
            <DayTable days={series} />
          ) : (
            <>
              <LineChart
                title="Comissão e gasto por dia"
                dates={dates}
                shaded={series.map((d) => d.settlement !== "SETTLED")}
                formatValue={money}
                formatAxis={(v) => (v === 0 ? "0" : `R$ ${new Intl.NumberFormat("pt-BR", { notation: "compact" }).format(v)}`)}
                formatDate={shortDate}
                series={[
                  { key: "revenue", label: "Comissão", color: "var(--series-1)", values: series.map((d) => d.revenue) },
                  { key: "spend", label: "Gasto", color: "var(--series-2)", values: series.map((d) => d.spend) },
                ]}
              />
            </>
          )}
        </div>
      </section>

      {series.length > 0 && !asTable && (
        <section className="rounded-lg border border-slate-800 bg-[var(--chart-surface)] p-4">
          <h2 className="text-sm font-semibold text-slate-200">ROI por dia</h2>
          <p className="mb-3 text-xs text-slate-500">
            Acima de zero a comissão cobriu o gasto. Considera só produtos com custo e receita
            medidos naquele dia.
          </p>
          <ColumnChart
            title="ROI por dia"
            dates={dates}
            values={series.map((d) => d.roi)}
            formatValue={roiPct}
            formatDate={shortDate}
          />
        </section>
      )}
    </div>
  );
}

function Key({ color, label }: { color: string; label: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className="inline-block h-0.5 w-4" style={{ background: color }} />
      {label}
    </span>
  );
}

function DayTable({ days }: { days: Day[] }) {
  return (
    <div className="max-h-80 overflow-auto">
      <table className="w-full text-left text-sm">
        <thead className="sticky top-0 bg-slate-900 text-xs text-slate-500">
          <tr>
            <th className="py-2 font-normal">Dia</th>
            <th className="py-2 text-right font-normal">Comissão</th>
            <th className="py-2 text-right font-normal">Gasto</th>
            <th className="py-2 text-right font-normal">ROI</th>
            <th className="py-2 pl-4 font-normal">Dado</th>
          </tr>
        </thead>
        <tbody>
          {[...days].reverse().map((d) => (
            <tr key={d.date} className="border-t border-slate-800/70">
              <td className="py-1.5 text-slate-300">{shortDate(d.date)}</td>
              <td className="py-1.5 text-right tabular-nums">{d.revenue === null ? MISSING : money(d.revenue)}</td>
              <td className="py-1.5 text-right tabular-nums">{d.spend === null ? MISSING : money(d.spend)}</td>
              <td className="py-1.5 text-right tabular-nums">{roiPct(d.roi)}</td>
              <td className="py-1.5 pl-4"><SettlementLabel settlement={d.settlement} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// Pedidos e comissão por dia, direto do relatório da Shopee, com ou sem origem (sub_id).
// Dia que nenhum sync cobriu aparece como "sem dado", nunca como R$ 0,00.
function EarningsTable({ rows, failed }: { rows: EarningsDay[]; failed: boolean }) {
  if (failed) return <ErrorBox what="os pedidos por dia" />;
  const covered = rows.filter((r) => r.covered);
  const total = covered.reduce((a, r) => a + (num(r.commission_estimated) ?? 0), 0);
  const orphan = covered.reduce((a, r) => a + (num(r.commission_unattributed) ?? 0), 0);
  const orders = covered.reduce((a, r) => a + (r.orders ?? 0), 0);
  const cell = (v: string | number | null, fmt: (n: number) => string) =>
    v === null || v === undefined ? "sem dado" : fmt(typeof v === "string" ? Number(v) : v);

  return (
    <section className="rounded-lg border border-slate-800 bg-[var(--chart-surface)] p-4">
      <h2 className="text-sm font-semibold text-slate-200">Pedidos e comissão por dia</h2>
      <p className="mb-3 text-xs text-slate-500">
        Vem do relatório de conversão da Shopee. Comissão estimada ainda pode mudar; a liquidada é a
        final. &quot;Sem origem&quot; = pedido de um link sem sub_id (gerado direto no app da
        Shopee): ele é seu, mas o MP não sabe de qual pin veio. &quot;sem dado&quot; = nenhum sync
        cobriu o dia.
      </p>
      <p className="mb-3 text-sm text-slate-300">
        No período: <strong>{orders}</strong> pedido(s), comissão estimada{" "}
        <strong>{money(total)}</strong>, dos quais {money(orphan)} sem origem.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="py-1.5">Dia</th>
              <th className="py-1.5 text-right">Cliques</th>
              <th className="py-1.5 text-right">Pedidos</th>
              <th className="py-1.5 text-right">Valor</th>
              <th className="py-1.5 text-right">Comissão est.</th>
              <th className="py-1.5 text-right">Liquidada</th>
              <th className="py-1.5 text-right">Sem origem</th>
              <th className="py-1.5 text-right">Gasto</th>
              <th className="py-1.5 text-right">ROI</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.date} className="border-t border-slate-800/70 tabular-nums">
                <td className="py-1.5 text-slate-300">{shortDate(r.date)}</td>
                <td className="py-1.5 text-right">{cell(r.clicks, integer)}</td>
                <td className="py-1.5 text-right">{cell(r.orders, integer)}</td>
                <td className="py-1.5 text-right">{cell(r.order_value, money)}</td>
                <td className="py-1.5 text-right">{cell(r.commission_estimated, money)}</td>
                <td className="py-1.5 text-right">{cell(r.commission_settled, money)}</td>
                <td className="py-1.5 text-right">{cell(r.commission_unattributed, money)}</td>
                <td className="py-1.5 text-right">{r.ad_spend === null ? MISSING : money(r.ad_spend)}</td>
                <td className="py-1.5 text-right">{roiPct(num(r.roi))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Empty() {
  return (
    <p className="py-10 text-center text-sm text-slate-500">
      Ainda não há performance consolidada neste período. Ela aparece depois do primeiro{" "}
      <code>performance/sync</code> + <code>performance/consolidate</code>.
    </p>
  );
}

function ErrorBox({ what }: { what: string }) {
  return (
    <p className="rounded border border-red-800/60 bg-red-950/30 p-3 text-sm text-red-300">
      Não foi possível carregar {what}.
    </p>
  );
}
