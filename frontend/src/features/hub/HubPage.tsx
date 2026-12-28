import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  checkHubOffer,
  getHubOffers,
  getHubStats,
  refreshHub,
  registerHubOffer,
  releaseHubOffer,
  removeHubOffer,
  type HubOffer,
} from "../../lib/api";
import { MISSING, integer, money, shortDate } from "../../lib/format";

const STATUS: Record<string, string> = {
  ACTIVE: "bg-emerald-900/40 text-emerald-100",
  HELD: "bg-amber-900/50 text-amber-100",
  OUT_OF_STOCK: "bg-red-900/40 text-red-100",
  EXPIRED: "bg-slate-800 text-slate-300",
  REMOVED: "bg-slate-800 text-slate-400",
};
const STATUS_LABEL: Record<string, string> = {
  ACTIVE: "No ar",
  HELD: "Segurada",
  OUT_OF_STOCK: "Esgotada",
  EXPIRED: "Fora da vitrine",
  REMOVED: "Retirada",
};
const STORE: Record<string, string> = { shopee: "Shopee", mercadolivre: "Mercado Livre", amazon: "Amazon" };
const num = (v: string) => (v.trim() ? Number(v.replace(",", ".")) : null);
const input = "rounded border border-slate-600 bg-slate-900 p-1 text-xs text-slate-100";

function RegisterForm({ onDone }: { onDone: () => void }) {
  const [f, setF] = useState({ marketplace: "mercadolivre", title: "", category: "", price: "", rating: "", url: "", image: "", expires: "" });
  const save = useMutation({
    mutationFn: () =>
      registerHubOffer({
        marketplace: f.marketplace,
        title: f.title,
        category: f.category || null,
        price: Number(f.price.replace(",", ".")),
        affiliate_url: f.url,
        rating: num(f.rating),
        image_url: f.image || null,
        expires_on: f.expires || null,
      }),
    onSuccess: () => {
      setF({ ...f, title: "", price: "", rating: "", url: "", image: "", expires: "" });
      onDone();
    },
  });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <details className="rounded border border-slate-700 p-3 text-sm text-slate-200">
      <summary className="cursor-pointer font-medium">Cadastrar oferta (Mercado Livre ou Amazon)</summary>
      <p className="mt-2 text-xs text-slate-400">
        Use o link final que você gerou (<code>meli.la</code> ou <code>link.amazon</code>); ele é guardado exatamente como veio.
        Na página, a Amazon não mostra preço (só “veja o preço atual na loja”).
      </p>
      <div className="mt-2 grid grid-cols-2 gap-2">
        <select value={f.marketplace} onChange={set("marketplace")} className={input}>
          <option value="mercadolivre">Mercado Livre</option>
          <option value="amazon">Amazon</option>
        </select>
        <input placeholder="Categoria (ex.: Casa)" value={f.category} onChange={set("category")} className={input} />
        <input placeholder="Título de busca" value={f.title} onChange={set("title")} className={`${input} col-span-2`} />
        <input placeholder="Preço atual" value={f.price} onChange={set("price")} className={input} />
        <input placeholder="Nota (ex.: 4,8)" value={f.rating} onChange={set("rating")} className={input} />
        <input placeholder="Link final de afiliado" value={f.url} onChange={set("url")} className={`${input} col-span-2`} />
        <input placeholder="Link da imagem (https)" value={f.image} onChange={set("image")} className={`${input} col-span-2`} />
        <label className="col-span-2 text-xs text-slate-400">
          Vale até (opcional){" "}
          <input type="date" value={f.expires} onChange={set("expires")} className={input} />
        </label>
      </div>
      <button
        disabled={!f.title || !f.price || !f.url || save.isPending}
        onClick={() => save.mutate()}
        className="mt-2 rounded bg-emerald-700 px-3 py-1 text-xs disabled:opacity-40"
      >
        Cadastrar no hub
      </button>
      {save.isError && <p className="mt-2 text-xs text-red-300">{(save.error as Error).message}</p>}
    </details>
  );
}

function OfferRow({ offer, onChange }: { offer: HubOffer; onChange: () => void }) {
  const [price, setPrice] = useState("");
  const act = useMutation({
    mutationFn: (kind: "check" | "stock" | "release" | "remove") => {
      const p = num(price);
      if (kind === "check") return checkHubOffer(offer.id, { price: p, rating: null, in_stock: true });
      if (kind === "stock") return checkHubOffer(offer.id, { price: null, rating: null, in_stock: false });
      if (kind === "release") return releaseHubOffer(offer.id, p);
      return removeHubOffer(offer.id);
    },
    onSuccess: () => {
      setPrice("");
      onChange();
    },
  });
  const live = offer.status === "ACTIVE" || offer.status === "HELD" || offer.status === "OUT_OF_STOCK";
  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-2 text-xs text-slate-200">
      <div className="flex flex-wrap items-center gap-2">
        <span className={`rounded px-2 py-0.5 ${STATUS[offer.status] ?? ""}`}>{STATUS_LABEL[offer.status] ?? offer.status}</span>
        <span className="text-slate-400">{STORE[offer.marketplace] ?? offer.marketplace}</span>
        <span className="font-medium">{offer.title}</span>
        <span className="text-slate-400">{offer.category ?? MISSING}</span>
        <span>{offer.price ? money(offer.price) : MISSING}</span>
        <span className="text-slate-400">nota {offer.rating ?? MISSING}</span>
        <span className="text-slate-400">comissão est. {offer.est_commission ? money(offer.est_commission) : MISSING}</span>
        {offer.expires_on && <span className="text-slate-400">até {shortDate(offer.expires_on)}</span>}
      </div>
      {offer.hold_reason && <p className="mt-1 text-amber-300">{offer.hold_reason}</p>}
      {live && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input placeholder="Preço hoje" value={price} onChange={(e) => setPrice(e.target.value)} className={`${input} w-24`} />
          <button onClick={() => act.mutate("check")} disabled={act.isPending} className="rounded bg-slate-700 px-2 py-1">
            Conferir preço
          </button>
          {(offer.status === "HELD" || offer.status === "OUT_OF_STOCK") && (
            <button onClick={() => act.mutate("release")} disabled={act.isPending} className="rounded bg-emerald-800 px-2 py-1">
              Liberar (preço hoje)
            </button>
          )}
          {offer.status === "ACTIVE" && (
            <button onClick={() => act.mutate("stock")} disabled={act.isPending} className="rounded bg-slate-700 px-2 py-1">
              Marcar esgotada
            </button>
          )}
          <button onClick={() => act.mutate("remove")} disabled={act.isPending} className="rounded bg-red-900/60 px-2 py-1">
            Retirar
          </button>
        </div>
      )}
      {act.isError && <p className="mt-1 text-red-300">{(act.error as Error).message}</p>}
    </div>
  );
}

export default function HubPage() {
  const qc = useQueryClient();
  const offers = useQuery({ queryKey: ["hub-offers"], queryFn: getHubOffers });
  const stats = useQuery({ queryKey: ["hub-stats"], queryFn: getHubStats });
  const reload = () => {
    void qc.invalidateQueries({ queryKey: ["hub-offers"] });
    void qc.invalidateQueries({ queryKey: ["hub-stats"] });
  };
  const refresh = useMutation({ mutationFn: refreshHub, onSuccess: reload });
  const items = offers.data?.items ?? [];
  const live = items.filter((o) => o.status === "ACTIVE").length;
  const days = stats.data?.days ?? [];
  const total = days.reduce((a, d) => ({ v: a.v + d.visitors, c: a.c + d.exit_clicks }), { v: 0, c: 0 });
  return (
    <div className="space-y-4">
      <h1 className="text-lg font-semibold text-slate-100">Hub de achadinhos</h1>
      <p className="text-xs text-slate-400">
        Página pública: <code>/achadinhos</code> (a bio das redes aponta para ela). {live} oferta(s) no ar.
      </p>
      <div className="flex items-center gap-2">
        <button
          onClick={() => refresh.mutate()}
          disabled={refresh.isPending}
          className="rounded bg-slate-700 px-3 py-1 text-xs text-slate-100 disabled:opacity-40"
        >
          Atualizar vitrine Shopee agora
        </button>
        {refresh.data && (
          <span className="text-xs text-slate-300">
            {refresh.data.created} nova(s), {refresh.data.updated} conferida(s), {refresh.data.held} segurada(s),{" "}
            {refresh.data.expired} fora da vitrine.
          </span>
        )}
        {refresh.isError && <span className="text-xs text-red-300">{(refresh.error as Error).message}</span>}
      </div>
      <div className="rounded border border-slate-700 p-3 text-sm text-slate-200">
        <div className="font-medium">Últimos 14 dias</div>
        <div className="mt-1 text-xs text-slate-300">
          {integer(total.v)} visitantes, {integer(total.c)} cliques de saída, taxa de saída{" "}
          {total.v ? `${((100 * total.c) / total.v).toFixed(1).replace(".", ",")}%` : MISSING}.
        </div>
        {stats.data && stats.data.top_offers.length > 0 && (
          <ul className="mt-2 space-y-1 text-xs text-slate-400">
            {stats.data.top_offers.slice(0, 5).map((o) => (
              <li key={o.offer_id}>
                {integer(o.exit_clicks)} cliques — {o.title}
              </li>
            ))}
          </ul>
        )}
      </div>
      <RegisterForm onDone={reload} />
      <div className="space-y-2">
        {offers.isError && <p className="text-sm text-red-300">Não consegui carregar as ofertas.</p>}
        {items.length === 0 && !offers.isLoading && <p className="text-sm text-slate-400">Nenhuma oferta ainda.</p>}
        {items.map((o) => (
          <OfferRow key={o.id} offer={o} onChange={reload} />
        ))}
      </div>
    </div>
  );
}
