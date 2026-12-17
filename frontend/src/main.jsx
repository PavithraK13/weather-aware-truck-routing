import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import "./style.css";

const NAMES = ["Low", "Moderate", "High", "Severe", "No Travel"];
const COLORS = ["#2e9e5b", "#e3b505", "#ef7d22", "#d7263d", "#6a1b9a"];
const when = (t) => new Date(t).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

function MapView({ data, selected, hour, onSelect }) {
  const el = useRef(), map = useRef(), routes = useRef(), heat = useRef([]);
  useEffect(() => {
    const m = (map.current = L.map(el.current, { preferCanvas: true }).setView([39, -97], 4));
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "© OpenStreetMap" }).addTo(m);
    m.createPane("heat").style.cssText = "z-index:350;filter:blur(8px);pointer-events:none";
    routes.current = L.layerGroup().addTo(m);
    return () => m.remove();
  }, []);
  useEffect(() => {
    if (!data) return;
    const renderer = L.canvas({ pane: "heat" });
    const layer = L.layerGroup(data.heat.map((p) => L.circleMarker([p.lat, p.lon],
      { renderer, pane: "heat", radius: 18, stroke: false, fillOpacity: 0.45 }))).addTo(map.current);
    heat.current = layer.getLayers();
    map.current.fitBounds(L.latLngBounds(data.routes.flatMap((r) => r.line)), { padding: [30, 30] });
    return () => { layer.remove(); renderer.remove(); };
  }, [data]);
  useEffect(() => {
    heat.current.forEach((c, i) => c.setStyle({ fillColor: COLORS[data.heat[i].levels[hour]] }));
  }, [data, hour]);
  useEffect(() => {
    routes.current.clearLayers();
    if (!data) return;
    [...data.routes].sort((a, b) => Number(a.id === selected) - Number(b.id === selected)).forEach((r) => {
      const on = r.id === selected;
      L.polyline(r.line, { color: on ? "#14532d" : "#64748b", weight: on ? 6 : 4 })
        .on("click", () => onSelect(r.id)).addTo(routes.current);
      r.checkpoints.forEach((c) => L.circleMarker([c.lat, c.lon],
        { radius: on ? 6 : 3, color: "#fff", weight: 1, fillColor: COLORS[c.level], fillOpacity: 1 })
        .bindPopup(`<b>${NAMES[c.level]}</b>, mile ${c.mile}<br>ETA ${when(c.eta)}<br>Wind ${c.wind} mph<br>Rain ${c.rain} in/hr<br>Snow ${c.snow} in/hr`)
        .addTo(routes.current));
    });
  }, [data, selected]);
  return <div ref={el} className="map" />;
}

function App() {
  const local = new Date(Date.now() - new Date().getTimezoneOffset() * 60000 + 3600000).toISOString().slice(0, 16);
  const [form, setForm] = useState({ origin: "Dallas, TX", destination: "Denver, CO", departure: local, weight: 35000, interval: 25 });
  const [data, setData] = useState(null), [selected, setSelected] = useState(0);
  const [hour, setHour] = useState(0), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const field = (k, label, type = "text") => (
    <label>{label}<input type={type} required value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} /></label>
  );
  async function submit(e) {
    e.preventDefault(); setBusy(true); setError(""); setData(null);
    try {
      const res = await fetch("/api/plan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...form, departure: new Date(form.departure).toISOString() })
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.error);
      setData(json); setSelected(json.best ?? 0); setHour(0);
    } catch (err) { setError(err.message); }
    setBusy(false);
  }
  return (
    <main>
      <aside>
        <h1>Route around the weather</h1>
        <form onSubmit={submit}>
          {field("origin", "Origin")}{field("destination", "Destination")}
          {field("departure", "Departure", "datetime-local")}{field("weight", "Load weight (lb)", "number")}
          <label>Check weather every<select value={form.interval} onChange={(e) => setForm({ ...form, interval: e.target.value })}>
            {[10, 25, 50].map((n) => <option key={n} value={n}>{n} miles</option>)}</select></label>
          <button disabled={busy}>{busy ? "Planning…" : "Plan routes"}</button>
        </form>
        {error && <p role="alert">{error}</p>}
        {data?.unsafe && <p role="alert">Every available route has No Travel conditions. No route is recommended; delay departure and try again.</p>}
        {data?.route_warning && <p role="status">{data.route_warning}</p>}
        {data?.routes.map((r) => (
          <button key={r.id} className={"card" + (r.id === selected ? " on" : "")} onClick={() => setSelected(r.id)}>
            <b>Route {r.id + 1}{r.id === data.best && !data.unsafe ? " (recommended)" : ""}</b>
            <span>{r.miles} mi, {r.hours.toFixed(1)} h, arrive {when(r.checkpoints.at(-1).eta)}</span>
            <span style={{ color: COLORS[r.maxLevel] }}>Worst: {NAMES[r.maxLevel]}. Average {r.avgRisk}</span>
            <span>No Travel {r.levelMiles[4]} mi, Severe {r.levelMiles[3]} mi, High {r.levelMiles[2]} mi</span>
          </button>
        ))}
        {data && <ol>{data.routes[selected].checkpoints.map((c) => (
          <li key={c.mile} style={{ borderColor: COLORS[c.level] }}>Mile {c.mile}: {NAMES[c.level]}, {when(c.eta)}</li>))}</ol>}
      </aside>
      <section>
        <MapView data={data} selected={selected} hour={hour} onSelect={setSelected} />
        {data && <div className="slider">
          <label>Forecast {hour} h after departure
            <input type="range" min="0" max="48" value={hour} onChange={(e) => setHour(+e.target.value)} /></label>
          <p>{NAMES.map((n, i) => <span key={n}><i style={{ background: COLORS[i] }} />{n}</span>)}</p>
        </div>}
      </section>
    </main>
  );
}
createRoot(document.getElementById("root")).render(<App />);
