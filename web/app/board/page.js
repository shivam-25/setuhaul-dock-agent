"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { board } from "../../lib/api";
import { useSession } from "../../lib/session";
import { useTableControls, Toolbar } from "../../components/table";

const hm = (t) => (t || "").slice(11, 16);

export default function Board() {
  const { user } = useSession();
  const [rows, setRows] = useState([]);
  const [now, setNow] = useState(null);
  const [err, setErr] = useState(null);

  // A hold lives for 120 seconds. A board fetched once can show that a slot is held but
  // never that the hold lapsed, which makes the middle state look permanent and hides the
  // only thing it is there to do. Polling is what turns HELD from a label into a state you
  // can watch expire.
  useEffect(() => {
    if (!user || user.role === "driver") return;
    let alive = true;
    const pull = () => board()
      .then((d) => { if (alive) { setRows(d.slots || []); setNow(d.now); } })
      .catch((e) => alive && setErr(String(e)));
    pull();
    const t = setInterval(pull, 2000);
    return () => { alive = false; clearInterval(t); };
  }, [user]);

  // Counted against the service clock the API echoes back, not the browser's: the demo runs
  // on a fixed 4 Aug 2026 clock, so Date.now() would report every hold as decades expired.
  const secsLeft = (until) => {
    if (!until || !now) return null;
    const ms = new Date(until).getTime() - new Date(now).getTime();
    return ms > 0 ? Math.ceil(ms / 1000) : null;
  };

  // The board is a grid, not a list. A search collapses it to the matching slots AND
  // their time columns together, so what is left is a found-location view rather than a
  // timetable with holes in it - a gap left behind by a hidden slot would read as "free",
  // which is the one thing a dock board must never say by accident. Matches are also
  // outlined, so a search that returns several is still scannable.
  const tc = useTableControls(rows, {
    searchKeys: ["dock_code", "dock_type", "facility_id", "appt_shipment", "slot_status",
                 "outage"],
    filters: [
      { key: "fac", label: "Facility",
        options: [...new Set(rows.map((r) => r.facility_id))],
        test: (r, v) => r.facility_id === v },
      { key: "type", label: "Dock type",
        options: [...new Set(rows.map((r) => r.dock_type))],
        test: (r, v) => r.dock_type === v },
    ],
  });

  if (!user) return null;
  if (user.role === "driver")
    return <main className="pad"><p className="empty">This page is for coordinators.</p></main>;
  if (err) return <main className="pad"><p className="empty">{err}</p></main>;

  const shown = tc.rows;
  const hit = new Set(tc.q.trim() ? shown.map((r) => r.slot_id) : []);
  const facs = [...new Set(shown.map((r) => r.facility_id))];
  const times = [...new Set(shown.map((r) => hm(r.slot_start_ts)))].sort();

  const cell = (r) => {
    if (!r) return { cls: "c-none", txt: "" };
    if (r.outage) return { cls: "c-out", txt: r.outage.split(",")[0].slice(0, 8) };
    // PENDING_CONFIRMATION and CONFIRMED are not the same thing and must not look the
    // same. A pending slot is capacity taken from everyone else while no promise has been
    // made to anyone - that is the state a coordinator has to be able to see and chase.
    if (r.appt_status === "PENDING_CONFIRMATION")
      return { cls: "c-pending", txt: r.appt_shipment?.slice(-4) || "pending" };
    if (r.appt_status) return { cls: "c-booked", txt: r.appt_shipment?.slice(-4) || "booked" };
    if (r.held_by) {
      const left = secsLeft(r.held_until);
      return { cls: "c-held", txt: left ? `${left}s` : "held" };
    }
    if (r.slot_status === "OPEN") return { cls: "c-open", txt: "open" };
    return { cls: "c-none", txt: r.slot_status?.slice(0, 6).toLowerCase() || "" };
  };

  return (
    <main className="pad">
      <header className="phead">
        <div><p className="eyebrow">Operations</p><h1>Dock board</h1></div>
        <Link href="/console" className="ghost small">← Overview</Link>
      </header>

      <Toolbar ctl={tc} noun="slots" placeholder="Search dock, shipment, status…" />

      {/* The brief's figure is two conversations reading one open slot and both being told
          yes. HELD is the state that makes that impossible, so the board names the three
          states rather than leaving a coordinator to infer them from colours. */}
      <p className="note">
        Four states, not two. <b>OPEN</b> — no claim. <b>HELD</b> — a thread owns the slot
        and no other driver is shown it; the cell counts down from 120s. In practice you will
        rarely catch this one: the lock is deleted in the same transaction that writes the
        appointment, so it lives for milliseconds unless a commit is abandoned. The state that
        actually lasts is <b>AWAITING WAREHOUSE</b> — capacity taken from every other driver
        while nothing has been promised to this one. <b>CONFIRMED</b> is the only state that
        is a promise. Separating the last two is the point: a coordinator has to be able to
        see what is pending on them.
        {now && <> Service clock <span className="mono">{now.slice(11, 16)}</span>, refreshing
        every 2s.</>}
      </p>

      <div className="legend">
        {[["open", "var(--ok)"], ["held — seconds remaining", "var(--hold)"],
          ["awaiting warehouse", "var(--pending)"],
          ["confirmed", "var(--booked)"], ["dock down or blocked", "var(--out)"]].map(([l, c]) => (
          <span key={l}><i style={{ background: c }} />{l}</span>))}
      </div>

      {facs.map((f) => {
        const docks = [...new Set(shown.filter((r) => r.facility_id === f)
                                      .map((r) => `${r.dock_code}|${r.dock_type}`))].sort();
        return (
          <section className="card" key={f}>
            <h2><i className="fdot" style={{ background: facs.indexOf(f) === 0
                 ? "var(--fac-a)" : "var(--fac-b)" }} />{f}</h2>
            <div className="scrollx">
              <table className="grid board">
                <thead>
                  <tr><th>Dock</th>{times.map((t) => <th key={t} className="mono">{t}</th>)}</tr>
                </thead>
                <tbody>
                  {docks.map((d) => {
                    const [code, type] = d.split("|");
                    return (
                      <tr key={d}>
                        <th className="rowh">
                          <span className="mono">{code}</span>
                          <em>{type}</em>
                        </th>
                        {times.map((t) => {
                          const r = shown.find((x) => x.facility_id === f && x.dock_code === code
                                                   && hm(x.slot_start_ts) === t);
                          const c = cell(r);
                          const lit = r && hit.size && hit.has(r.slot_id);
                          return <td key={t} className={`cell ${c.cls}${lit ? " lit" : ""}`}
                                     title={r ? `${code} ${t} — ${c.txt || r.slot_status}` : ""}>
                            {c.txt}</td>;
                        })}
                      </tr>);
                  })}
                </tbody>
              </table>
            </div>
          </section>
        );
      })}
    </main>
  );
}
