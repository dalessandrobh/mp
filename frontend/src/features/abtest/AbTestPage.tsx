import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { closeAbTest, getAbTests, runAbToday, startAbTest, type AbGroup } from "../../lib/api";
import { MISSING, integer, money, shortDate } from "../../lib/format";

const GROUP_LABEL: Record<string, string> = {
  direto: "Direto (link do produto no post)",
  hub: "Hub (post diz “link na bio”)",
};

function GroupCard({ name, g }: { name: string; g: AbGroup }) {
  return (
    <div className="rounded border border-slate-700 p-3 text-sm text-slate-200">
      <div className="font-medium">{GROUP_LABEL[name]}</div>
      <div className="mt-1 text-xs text-slate-300">
        {integer(g.posts)} post(s) · {g.exit_clicks === null ? MISSING : integer(g.exit_clicks)} cliques de saída ·{" "}
        {g.clicks_per_post === null ? MISSING : String(g.clicks_per_post).replace(".", ",")} por post
      </div>
      <div className="text-xs text-slate-400">
        pedidos {g.orders === null ? MISSING : integer(g.orders)} · comissão {g.commission === null ? MISSING : money(g.commission)}
      </div>
    </div>
  );
}

export default function AbTestPage() {
  const qc = useQueryClient();
  const tests = useQuery({ queryKey: ["ab-tests"], queryFn: getAbTests });
  const reload = () => void qc.invalidateQueries({ queryKey: ["ab-tests"] });
  const start = useMutation({ mutationFn: () => startAbTest(7), onSuccess: reload });
  const close = useMutation({ mutationFn: closeAbTest, onSuccess: reload });
  const run = useMutation({ mutationFn: runAbToday, onSuccess: reload });
  const items = tests.data?.items ?? [];
  const open = items.find((t) => t.test.status === "OPEN");
  const shown = open ?? items[0];

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-semibold text-slate-100">Teste direto × hub (Instagram)</h1>
      <p className="text-xs text-slate-400">
        Um par de produtos parecidos por dia, um em cada grupo, sorteado. A Muse lê os pares na aba “Teste IG” da
        planilha. A bio do Instagram deve apontar para <code>/achadinhos?src=ig</code>. Durante o teste, o produto do
        grupo direto some do hub. O MP mostra os números; quem decide é você.
      </p>
      {!open && (
        <button
          onClick={() => start.mutate()}
          disabled={start.isPending}
          className="rounded bg-emerald-700 px-3 py-1 text-xs text-slate-100 disabled:opacity-40"
        >
          Abrir teste de 7 dias
        </button>
      )}
      {start.isError && <p className="text-xs text-red-300">{(start.error as Error).message}</p>}
      {shown && (
        <>
          <div className="rounded border border-slate-700 p-3 text-sm text-slate-200">
            <div>
              <b>{shown.test.name}</b> — {shown.test.status === "OPEN" ? "aberto" : "encerrado"} desde{" "}
              {shortDate(shown.test.started_on)} · {shown.test.days_with_pair} de {shown.test.min_days} dias com par
            </div>
            <div className="mt-2 text-xs text-amber-200">{shown.verdict}</div>
            {shown.test.status === "OPEN" && (
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <button
                  onClick={() => run.mutate(shown.test.id)}
                  disabled={run.isPending}
                  className="rounded bg-slate-700 px-3 py-1 text-xs disabled:opacity-40"
                >
                  Gerar o par de hoje agora
                </button>
                <button
                  onClick={() => close.mutate(shown.test.id)}
                  disabled={close.isPending}
                  className="rounded bg-red-900/60 px-3 py-1 text-xs disabled:opacity-40"
                >
                  Encerrar teste
                </button>
              </div>
            )}
            {run.data && (
              <div className="mt-2 text-xs text-slate-300">
                Planilha: {run.data.sheet.error ? `erro — ${run.data.sheet.error}` : `${run.data.sheet.written ?? 0} linha(s) nova(s)`}
                {run.data.notes.map((n) => (
                  <div key={n} className="text-amber-300">
                    {n}
                  </div>
                ))}
              </div>
            )}
            {run.isError && <div className="mt-2 text-xs text-red-300">{(run.error as Error).message}</div>}
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            <GroupCard name="direto" g={shown.groups.direto} />
            <GroupCard name="hub" g={shown.groups.hub} />
          </div>
          <div className="space-y-1">
            {shown.pairs.map((p) => (
              <div key={`${p.day}-${p.group}-${p.title}`} className="rounded border border-slate-800 bg-slate-900/40 p-2 text-xs text-slate-300">
                {shortDate(p.day)} · <b>{p.group}</b> · {p.title} · {p.theme} · {p.price ? money(p.price) : MISSING} · par por {p.quality} ·{" "}
                {p.on_sheet ? "na planilha" : "ainda fora da planilha"}
              </div>
            ))}
          </div>
        </>
      )}
      {!shown && !tests.isLoading && <p className="text-sm text-slate-400">Nenhum teste ainda.</p>}
    </div>
  );
}
