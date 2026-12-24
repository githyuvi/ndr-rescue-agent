import { useState, type FormEvent } from "react";
import { api } from "../shared/api";
import { formatDateTime, humanise } from "../shared/format";
import { FIXES, LANGUAGES, TONES, type BrandConfig } from "../shared/types";
import { ErrorNote, Loading } from "../shared/ui";
import { useLoad } from "../shared/useLoad";
import { useMe } from "./ConsoleApp";

export default function Brands() {
  const lead = useMe().role === "ops_lead";
  const brands = useLoad(() => api.get<BrandConfig[]>("/api/brands"), "brands");
  return (
    <section className="page">
      <h1>Brands</h1>
      {!lead && <p className="muted">Only an ops lead can change brand settings.</p>}
      <ErrorNote error={brands.error} />
      {!brands.data && !brands.error && <Loading />}
      <div className="grid">
        {brands.data?.map((brand) => (
          <Brand key={`${brand.brand}:${brand.updated_at}`} brand={brand} editable={lead} saved={brands.reload} />
        ))}
      </div>
    </section>
  );
}

function Brand({ brand, editable, saved }: { brand: BrandConfig; editable: boolean; saved: () => Promise<void> }) {
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const name = brand.brand === "_default" ? "Default (other brands)" : brand.brand;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(undefined);
    try {
      await api.put(`/api/brands/${encodeURIComponent(brand.brand)}`, {
        tone: form.get("tone"),
        languages: form.getAll("languages"),
        allowed_actions: form.getAll("allowed_actions"),
        ops_contact: form.get("ops_contact"),
      });
      await saved();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card stack" onSubmit={submit} aria-label={name}>
      <h2>{name}</h2>
      <fieldset disabled={!editable || busy} className="stack">
        <label>Tone
          <select name="tone" defaultValue={brand.tone}>
            {TONES.map((t) => <option key={t} value={t}>{humanise(t)}</option>)}
          </select>
        </label>
        <fieldset className="checks">
          <legend>Opener languages</legend>
          {LANGUAGES.map((l) => (
            <label key={l}><input type="checkbox" name="languages" value={l} defaultChecked={brand.languages.includes(l)} />{l}</label>
          ))}
        </fieldset>
        <fieldset className="checks">
          <legend>Allowed fixes</legend>
          {FIXES.map((a) => (
            <label key={a}><input type="checkbox" name="allowed_actions" value={a} defaultChecked={brand.allowed_actions.includes(a)} />{humanise(a)}</label>
          ))}
        </fieldset>
        <label>Ops contact shown to customers
          <input name="ops_contact" minLength={3} maxLength={80} required defaultValue={brand.ops_contact} />
        </label>
        {editable && <button>Save</button>}
      </fieldset>
      <ErrorNote error={error} />
      <p className="muted">Updated {formatDateTime(brand.updated_at)}{brand.updated_by ? ` by ${brand.updated_by}` : ""}</p>
    </form>
  );
}
