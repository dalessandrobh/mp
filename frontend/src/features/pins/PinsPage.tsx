import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { getPinMeasurement, getPins, markPinPosted, syncPinsSheet, type PinCard } from "../../lib/api";

// Campo com o texto já selecionável de uma vez (um toque seleciona tudo) e botão de copiar.
function CopyField({ label, value, multiline = false }: { label: string; value: string; multiline?: boolean }) {
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false); // sem permissão: o texto continua selecionável com um toque
    }
  };

  return (
    <div>
      <div className="mb-1 flex items-center justify-between">
        <span className="text-xs font-medium uppercase tracking-wide text-slate-400">{label}</span>
        <button
          type="button"
          onClick={copy}
          className="rounded border border-slate-600 px-2 py-0.5 text-xs text-slate-200"
        >
          {copied ? "✓ Copiado" : "Copiar"}
        </button>
      </div>
      <div
        className={`select-all rounded bg-slate-900 p-2 text-sm text-slate-100 ${
          multiline ? "whitespace-pre-wrap break-words" : "break-all"
        }`}
      >
        {value}
      </div>
    </div>
  );
}

function BeforeAfter({ pin, bannerOn }: { pin: PinCard; bannerOn: boolean }) {
  return (
    <details className="rounded border border-slate-700 p-3 text-sm text-slate-200">
      <summary className="cursor-pointer font-medium">
        Antes e depois (criativo com preço e título de busca) · tema: {pin.theme}
      </summary>
      <p className="mt-2 text-xs text-slate-400">
        {bannerOn
          ? "O criativo com preço está LIGADO: é a imagem que vai para a planilha."
          : "O criativo com preço está desligado: a planilha segue com a imagem original. Aprove aqui e ligue com PIN_PRICE_BANNER=true."}
      </p>
      <div className="mt-2 flex flex-wrap gap-4">
        <figure className="space-y-1">
          <img src={pin.image_original_url} alt="" loading="lazy" className="h-64 w-44 rounded bg-slate-800 object-cover" />
          <figcaption className="text-xs text-slate-400">Antes (original)</figcaption>
        </figure>
        <figure className="space-y-1">
          <img src={pin.image_price_url} alt="" loading="lazy" className="h-64 w-44 rounded bg-slate-800 object-cover" />
          <figcaption className="text-xs text-slate-400">Depois (com preço)</figcaption>
        </figure>
        <div className="min-w-[14rem] flex-1 space-y-2 text-xs">
          <div>
            <div className="text-slate-400">Título antes</div>
            <div className="rounded bg-slate-900 p-2">{pin.title_before}</div>
          </div>
          <div>
            <div className="text-slate-400">Título de busca (depois)</div>
            <div className="rounded bg-slate-900 p-2">{pin.title}</div>
          </div>
        </div>
      </div>
    </details>
  );
}

function Measurement() {
  const q = useQuery({ queryKey: ["pin-measurement", "theme"], queryFn: () => getPinMeasurement("theme") });
  const rows = q.data?.items ?? [];
  return (
    <section className="space-y-2">
      <h2 className="font-medium text-slate-100">Clique de saída por tema</h2>
      <p className="text-xs text-slate-400">
        Cliques de saída do Pinterest e vendas entram por importação; enquanto não entram aparece “sem
        dado”. EPC = comissão real ÷ cliques de saída.
      </p>
      {q.isError && <p role="alert" className="text-sm text-red-300">{(q.error as Error).message}</p>}
      {rows.length > 0 && (
        <table className="w-full text-left text-xs text-slate-200">
          <thead className="text-slate-400">
            <tr>
              <th>Tema</th>
              <th>Pins</th>
              <th>Comissão est.</th>
              <th>Cliques de saída</th>
              <th>Vendas</th>
              <th>EPC</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={String(r.key)} className="border-t border-slate-800">
                <td>{r.label}</td>
                <td>{r.pins}</td>
                <td>R$ {Number(r.est_commission).toFixed(2).replace(".", ",")}</td>
                <td>{r.outbound_clicks ?? "sem dado"}</td>
                <td>{r.sales ?? "sem dado"}</td>
                <td>{r.epc ? `R$ ${Number(r.epc).toFixed(2).replace(".", ",")}` : "sem dado"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function PinItem({ pin, onPosted, bannerOn }: { pin: PinCard; onPosted: () => void; bannerOn: boolean }) {
  const mark = useMutation({ mutationFn: () => markPinPosted(pin.creative_id), onSuccess: onPosted });

  return (
    <li className={`space-y-4 rounded border border-slate-700 p-4 ${pin.posted ? "opacity-60" : ""}`}>
      <div className="flex gap-4">
        <img
          src={pin.image_url}
          alt=""
          loading="lazy"
          className="h-36 w-24 shrink-0 rounded bg-slate-800 object-cover"
        />
        <div className="min-w-0 flex-1 space-y-2">
          <div className="text-xs text-slate-400">
            {pin.posted ? "●" : "◔"} <strong>{pin.unified_label}</strong>
            {pin.commission && <span className="ml-2">· comissão est. R$ {pin.commission.replace(".", ",")}</span>}
            {pin.sheet_note && <span className="ml-2 text-amber-300">· planilha: {pin.sheet_note}</span>}
            {pin.post_url && (
              <a href={pin.post_url} target="_blank" rel="noopener noreferrer" className="ml-2 text-sky-400 underline">
                ver pin
              </a>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            <a
              href={pin.pin_it_url}
              target="_blank"
              rel="noopener noreferrer"
              className="rounded bg-slate-200 px-3 py-1.5 text-sm font-medium text-slate-900"
            >
              Abrir no Pinterest
            </a>
            <a
              href={pin.image_url}
              target="_blank"
              rel="noopener noreferrer"
              className="rounded border border-slate-600 px-3 py-1.5 text-sm text-slate-200"
            >
              Abrir imagem
            </a>
            {!pin.posted && (
              <button
                type="button"
                onClick={() => mark.mutate()}
                disabled={mark.isPending}
                className="rounded border border-slate-600 px-3 py-1.5 text-sm text-slate-200 disabled:opacity-50"
              >
                {mark.isPending ? "Salvando…" : "Marcar como postado"}
              </button>
            )}
          </div>
          {mark.isError && (
            <p role="alert" className="text-xs text-amber-200">
              {(mark.error as Error).message}
            </p>
          )}
        </div>
      </div>

      <div className="space-y-3">
        <CopyField label="Título do pin" value={pin.title} />
        <CopyField label="Descrição" value={pin.description} multiline />
        <CopyField label="Link de destino (pin orgânico)" value={pin.link} />
        <CopyField label="Quadro sugerido" value={pin.board ?? "escolha você"} />
        <CopyField label="URL da imagem" value={pin.image_url} />
      </div>
      <BeforeAfter pin={pin} bannerOn={bannerOn} />
    </li>
  );
}

export default function PinsPage() {
  const queryClient = useQueryClient();
  const pins = useQuery({ queryKey: ["pins"], queryFn: getPins });
  const sync = useMutation({
    mutationFn: syncPinsSheet,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["pins"] }),
  });

  return (
    <div className="max-w-3xl space-y-6">
      <header>
        <h1 className="text-lg font-semibold text-slate-100">Pins do dia</h1>
        <p className="mt-1 text-sm text-slate-400">
          Toque em <strong>Abrir no Pinterest</strong>: a janela já vem com imagem, link e
          descrição. Escolha o quadro e salve. Depois marque como postado aqui. Postar de 1 a 3
          por dia rende mais que o pacote inteiro de uma vez.
        </p>
      </header>

      {pins.isLoading && <p className="text-sm text-slate-400">Carregando…</p>}
      {pins.isError && (
        <p role="alert" className="rounded border border-amber-700 bg-amber-950/40 p-3 text-sm text-amber-200">
          {(pins.error as Error).message}
        </p>
      )}

      {pins.data && (
        <>
          <p className="text-sm text-slate-300">
            {pins.data.pending} {pins.data.pending === 1 ? "pin falta" : "pins faltam"} postar
            (últimos 3 dias), comissão estimada somada de R${" "}
            {Number(pins.data.pending_commission_sum).toFixed(2).replace(".", ",")}.
          </p>
          <p className="rounded bg-slate-800 p-2 text-xs text-slate-300">
            Comissão estimada calibrada pela taxa realmente paga: fator{" "}
            <strong>{Number(pins.data.calibration.factor).toFixed(2).replace(".", ",")}</strong> sobre o percentual
            anunciado ({pins.data.calibration.source}).{" "}
            {pins.data.calibration.observed_rate &&
              `Teto de ${pins.data.calibration.cap ? (Number(pins.data.calibration.cap) * 100).toFixed(1).replace(".", ",") : "—"}% (maior taxa já paga). Taxa média paga: ${(Number(pins.data.calibration.observed_rate) * 100).toFixed(1).replace(".", ",")}% em ${pins.data.calibration.orders} pedido(s).`}
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => sync.mutate()}
              disabled={sync.isPending}
              className="rounded border border-slate-600 px-3 py-1.5 text-sm text-slate-200 disabled:opacity-50"
            >
              {sync.isPending ? "Lendo a planilha…" : "Sincronizar com a planilha"}
            </button>
            {sync.data && (
              <span className="text-xs text-slate-400">
                {sync.data.error
                  ? sync.data.error
                  : `${sync.data.matched} linha(s) casadas, ${sync.data.published} publicada(s) novas, ${sync.data.approved} aprovada(s) novas`}
              </span>
            )}
            {sync.isError && <span className="text-xs text-amber-200">{(sync.error as Error).message}</span>}
          </div>
          {pins.data.items.length === 0 && (
            <p className="text-sm text-slate-400">
              Nenhum pin gerado ainda. O pacote sai às 06:00.
            </p>
          )}
          <ul className="space-y-3">
            {pins.data.items.map((pin) => (
              <PinItem
                key={pin.creative_id}
                pin={pin}
                bannerOn={pins.data.price_banner_enabled}
                onPosted={() => queryClient.invalidateQueries({ queryKey: ["pins"] })}
              />
            ))}
          </ul>
          <Measurement />
        </>
      )}
    </div>
  );
}
