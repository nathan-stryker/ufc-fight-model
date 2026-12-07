/* Rewrite History -- step into the losing corner of a famous fight and try
   to change the result. Each round is three ~100-second phases; you call a
   tactic for each one, the opponent's AI calls its own from how they really
   fought, and both fighters' numbers are the ones they carried INTO that
   fight (src/build_games_data.py). The engine (RH.Engine) is pure -- no DOM
   -- so it can be balance-tested by simulation; the UI sits below it. */
(function () {
  "use strict";

  // ---------- tactics ----------
  const TACTICS = {
    standing: [
      { id: "pressure", name: "Pressure", desc: "Walk them down, high volume" },
      { id: "counter", name: "Counter", desc: "Stay patient, make them miss" },
      { id: "kicks", name: "Kicks & range", desc: "Chop the legs, keep distance" },
      { id: "swing", name: "Swing big", desc: "Load up for the knockout. Risky" },
      { id: "takedown", name: "Shoot", desc: "Change levels for the takedown" },
      { id: "clinch", name: "Clinch", desc: "Close the distance, tie up" },
    ],
    clinch: [
      { id: "dirty", name: "Knees & elbows", desc: "Hurt them in close" },
      { id: "trip", name: "Trip", desc: "Drag it to the mat" },
      { id: "separate", name: "Break away", desc: "Back to open space" },
    ],
    top: [
      { id: "gnp", name: "Ground & pound", desc: "Posture up and let the hands go" },
      { id: "sub", name: "Hunt the sub", desc: "Chase a finish. They may escape" },
      { id: "hold", name: "Control", desc: "Pin them, bank the round" },
      { id: "standup", name: "Let them up", desc: "Back to the feet" },
    ],
    bottom: [
      { id: "getup", name: "Get up", desc: "Wall-walk back to the feet" },
      { id: "guardsub", name: "Attack from guard", desc: "Look for a sub off your back" },
      { id: "tieup", name: "Tie up", desc: "Hold on and survive" },
    ],
  };
  const NAME = {};
  Object.values(TACTICS).flat().forEach((t) => (NAME[t.id] = t.name));

  // Standing edge of tactic a over b (antisymmetric). Counter beats the
  // forward stuff, kicks beat waiting, pressure crowds kickers, shooting
  // under a big swing is the classic level change.
  const EDGE = {};
  const pair = (a, b, v) => { (EDGE[a] = EDGE[a] || {})[b] = v; (EDGE[b] = EDGE[b] || {})[a] = -v; };
  Object.keys({ pressure: 1, counter: 1, kicks: 1, swing: 1, takedown: 1, clinch: 1 }).forEach((t) => pair(t, t, 0));
  pair("counter", "pressure", 0.5); pair("counter", "swing", 0.8); pair("kicks", "counter", 0.5);
  pair("pressure", "kicks", 0.4); pair("swing", "pressure", 0.25); pair("swing", "kicks", 0.35);
  pair("takedown", "pressure", 0.45); pair("takedown", "swing", 0.75); pair("counter", "takedown", 0.35);
  pair("takedown", "kicks", 0.25); pair("takedown", "clinch", 0.1); pair("clinch", "kicks", 0.45);
  pair("clinch", "swing", 0.3); pair("clinch", "pressure", 0.1); pair("counter", "clinch", 0.2);

  const VOL = { pressure: 1.2, counter: 0.75, kicks: 0.95, swing: 0.75, takedown: 0.3, clinch: 0.45 };
  const DMG = { pressure: 1.0, counter: 1.3, kicks: 0.85, swing: 1.9, takedown: 0.5, clinch: 0.8 };
  const COST = { pressure: 7, counter: 3, kicks: 5, swing: 8, takedown: 8, clinch: 6, dirty: 6, trip: 6, separate: 3,
                 gnp: 6, sub: 6, hold: 3, standup: 1, getup: 7, guardsub: 5, tieup: 2 };
  const PHASE_SECS = 100;

  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
  const last = (n) => n.split(" ").filter((w) => !/^(jr\.?|sr\.?|ii|iii|iv)$/i.test(w)).pop();
  function poisson(lam, rnd) {
    if (lam <= 0) return 0;
    const L = Math.exp(-lam); let k = 0, p = 1;
    do { k++; p *= rnd(); } while (p > L && k < 60);
    return k - 1;
  }
  const pick = (arr, rnd) => arr[Math.floor(rnd() * arr.length)];
  const clock = (secs) => `${Math.floor(secs / 60)}:${String(Math.floor(secs % 60)).padStart(2, "0")}`;

  // ---------- engine ----------
  // boost: the opponent's offense multiplier from calibrate() -- "history
  // pushes back" so every fight starts equally hard, whatever the stats say.
  function Engine(sc, rnd, boost) {
    rnd = rnd || Math.random;
    boost = boost || sc._boost || 1;
    const mk = (f, side) => ({ ...f, side, last: last(f.name), hp: 100, stam: 100, s: f.stats });
    const P = mk(sc.player, "p"), O = mk(sc.opp, "o");
    const st = {
      sc, P, O, round: 1, phase: 0, pos: "standing", over: false, result: null, pending: null,
      roundPts: { p: 0, o: 0 }, rounds: [], log: [], last: { p: null, o: null },
    };
    // Each line carries its phase number so the feed can show the newest
    // phase first while keeping each phase's lines in the order they happened.
    st.step = 0;
    const lg = (text, cls) => st.log.push({ step: st.step, round: st.round, t: clock(Math.min((st.phase + 1) * PHASE_SECS, 300)), text, cls: cls || "" });
    const fat = (F) => 0.6 + 0.4 * F.stam / 100;
    const power = (F) => Math.sqrt(clamp(F.s.kd15 / 0.25, 0.4, 3));
    const chin = (F) => 1 + 2.2 * (F.rec.ko_l / Math.max(F.rec.fights, 4)) + 0.6 * (1 - F.hp / 100);
    const other = (F) => (F === P ? O : P);
    const trapOn = () => sc.trap && sc.trap.rounds.includes(st.round) && st.last.p === sc.trap.tactic;
    // The key plan carries into the positions it leads to: a clinch key
    // helps in the clinch, a takedown key helps on top.
    const KEY_FAMILY = { clinch: ["clinch", "dirty", "trip", "gnp", "sub", "hold"], takedown: ["takedown", "trip", "gnp", "sub", "hold"],
                         kicks: ["kicks"], counter: ["counter"], pressure: ["pressure"], swing: ["swing"] };
    const isKey = (F, t) => F === P && (KEY_FAMILY[sc.key] || [sc.key]).includes(t);
    // The boost mostly lands as harder shots, not more of them, so strike
    // counts stay believable.
    const keyMult = (F, t) => (isKey(F, t) ? 1.35 : 1) * (F === O ? Math.pow(boost, 0.35) : 1);
    const hurt = (F) => (F === O ? Math.pow(boost, 0.65) : 1);

    function finish(W, method, detail) {
      const secs = st.phase * PHASE_SECS + Math.floor(15 + rnd() * (PHASE_SECS - 20));
      st.over = true;
      st.result = { winner: W.side, method, detail, round: st.round, time: clock(Math.min(secs, 299)),
                    secs: (st.round - 1) * 300 + Math.min(secs, 299) };
      lg(`${W.last.toUpperCase()} WINS by ${method}${detail ? " (" + detail + ")" : ""}, round ${st.round}.`, W === P ? "win" : "loss");
    }

    // AI tactic choice: weights from how the opponent really fights, nudged
    // toward how they actually won this fight once that round arrives.
    function aiPick(F) {
      const s = F.s, hist = sc.history, finRound = hist.round, foe = other(F);
      const posFor = st.pos === "standing" || st.pos === "clinch" ? st.pos : ((st.pos === "top") === (F === P) ? "top" : "bottom");
      let w = {};
      if (posFor === "standing") {
        w = { pressure: s.slpm / 3.5, counter: 0.9 * s.def / 0.55, kicks: 0.8, swing: 0.5 * s.kd15 / 0.25,
              takedown: 0.9 * s.td15 / 1.4, clinch: 0.5 * s.ctrl / 0.12 };
        if (F === O && st.round >= finRound - 1) {
          if (/KO/.test(hist.method)) { w.counter *= 1.4; w.swing *= 1.3; w.kicks *= /Kick/.test(hist.detail) ? 1.6 : 1; }
          if (/Submission/.test(hist.method)) w.takedown *= 1.7;
        }
        if (F.hp < 40) { w.clinch *= 1.6; w.takedown *= 1.3; w.swing *= 0.6; }
        if (foe.hp < 35) { w.pressure *= 1.6; w.swing *= 1.5; }
      } else if (posFor === "clinch") {
        w = { dirty: s.slpm / 3.5, trip: s.td15 / 1.4, separate: 0.6 };
      } else if (posFor === "top") {
        w = { gnp: s.slpm / 3.5, sub: s.sub15 / 0.5, hold: s.ctrl / 0.12, standup: 0.15 };
        if (foe.hp < 40) w.gnp *= 1.8;
      } else {
        w = { getup: 1.2 * s.tddef / 0.62, guardsub: 0.4 * s.sub15 / 0.5, tieup: 0.5 };
      }
      const tot = Object.values(w).reduce((a, b) => a + Math.max(b, 0.02), 0);
      let r = rnd() * tot;
      for (const [k, v] of Object.entries(w)) { r -= Math.max(v, 0.02); if (r <= 0) return k; }
      return Object.keys(w)[0];
    }

    function strike(A, a, D, d, mult, vocab) {
      const E = (EDGE[a] && EDGE[a][d] !== undefined ? EDGE[a][d] : 0) + (A === O && trapOn() ? 0.5 : 0) + (isKey(A, a) ? 0.25 : 0);
      const lam = A.s.slpm * (PHASE_SECS / 60) * (VOL[a] || 0.8) * fat(A) * (1 + 0.45 * E)
                * Math.sqrt(clamp((1 - D.s.def) / 0.45, 0.5, 1.8)) * keyMult(A, a) * (mult || 1);
      const landed = poisson(Math.max(lam, 0), rnd);
      const dm = DMG[a] || 0.8;
      D.hp -= landed * dm * 0.62 * power(A) * hurt(A) * (0.85 + 0.3 * rnd()) * Math.sqrt(chin(D));
      let pkd = 0.0055 * dm * power(A) * chin(D) * (1 + 0.9 * Math.max(E, 0)) * (A === O ? boost : 1);
      if (A === O && trapOn()) pkd *= 5;
      const kd = landed > 0 && rnd() < 1 - Math.pow(1 - pkd, landed);
      st.roundPts[A.side] += landed * (0.6 + 0.4 * dm) + (kd ? 9 : 0);
      return { landed, kd, E };
    }

    function standing(pT, oT) {
      const out = { p: strike(P, pT, O, oT), o: strike(O, oT, P, pT) };
      const lines = [];
      const say = (A, r, t) => {
        if (!r.landed) return;
        const D = other(A);
        const v = { pressure: ["marches forward behind combinations", "backs " + D.last + " up with volume"],
                    counter: ["times " + D.last + " coming in", "makes " + D.last + " miss and pays it back"],
                    kicks: ["chops the lead leg", "snaps kicks from the outside"],
                    swing: ["loads up and lets it fly", "throws heat"],
                    takedown: ["mixes in strikes on the way in"], clinch: ["digs to the body in close"] }[t];
        lines.push(`${A.last} ${pick(v, rnd)} -- ${r.landed} significant strike${r.landed === 1 ? "" : "s"} land.`);
      };
      say(P, out.p, pT); say(O, out.o, oT);
      lines.forEach((l) => lg(l));
      // Knockdowns trump everything else in the phase.
      if (out.o.kd && (!out.p.kd || rnd() < 0.5)) {
        const how = oT === "kicks" ? "a kick upstairs" : pick(["a short counter", "a clean right hand", "a left hook"], rnd);
        lg(`${O.last.toUpperCase()} DROPS ${P.last.toUpperCase()} with ${how}!${trapOn() ? " Sound familiar?" : ""}`, "loss");
        P.hp -= 14; st.pending = { type: "kd_against", how: oT === "kicks" ? "Head Kick" : "Punch" };
        return;
      }
      if (out.p.kd) {
        lg(`${P.last.toUpperCase()} DROPS ${O.last.toUpperCase()}! ${O.last} is hurt.`, "win");
        O.hp -= 14; st.pending = { type: "kd_for", how: pT === "kicks" ? "Head Kick" : "Punch" };
        return;
      }
      // Takedowns, then clinch entries.
      const tdP = (A, a, D, d) => clamp(A.s.tdacc * (1 - D.s.tddef) * 2.6 * (1 + 0.5 * ((EDGE[a] && EDGE[a][d]) || 0)) * fat(A) * keyMult(A, a), 0.04, 0.88);
      let shooter = null;
      if (pT === "takedown" && oT === "takedown") {
        const pp = P.s.tdacc * (1 - O.s.tddef), po = O.s.tdacc * (1 - P.s.tddef);
        shooter = rnd() < pp / (pp + po || 1) ? P : O;
        lg("Both fighters shoot at once -- a scramble.");
        if (rnd() < 0.55) return takedownLands(shooter);
        lg("They come up separated.");
        return;
      }
      for (const [A, a, D, d] of [[P, pT, O, oT], [O, oT, P, pT]]) {
        if (a !== "takedown") continue;
        if (rnd() < tdP(A, a, D, d)) return takedownLands(A);
        A.stam -= 3;
        lg(`${A.last} shoots -- ${D.last} ${pick(["sprawls and stuffs it", "stays on the feet", "shrugs it off at the fence"], rnd)}.`);
        if (d === "counter") { D.hp -= 0; st.roundPts[D.side] += 2; lg(`${D.last} punishes the failed shot.`); }
      }
      for (const [A, a, D, d] of [[P, pT, O, oT], [O, oT, P, pT]]) {
        if (a === "clinch" && rnd() < clamp((0.5 + 0.3 * ((EDGE[a] && EDGE[a][d]) || 0)) * keyMult(A, a), 0.2, 0.9)) {
          st.pos = "clinch"; lg(`${A.last} closes the distance and ties up against the fence.`); return;
        }
      }
    }

    // Repeating the real mistake in the round it happened gives history a
    // shot at the exact finish from that night.
    function historyMoment() {
      const h = sc.history, yr = sc.date.slice(0, 4);
      if (/Submission/.test(h.method)) {
        st.pos = "bottom"; st.backTaken = true; st.roundPts.o += 5;
        lg(`${O.last.toUpperCase()} TAKES YOUR BACK. This is how it went in ${yr}...`, "loss");
        endPhase();
        return;
      }
      const kick = /Kick/.test(h.detail);
      lg(`${kick ? "THE HEAD KICK" : "THE COUNTER"} -- ${O.last.toUpperCase()} lands the shot from ${yr}. ${P.last} goes down!`, "loss");
      P.hp -= 22; st.pending = { type: "kd_against", how: kick ? "Head Kick" : "Punch", history: true };
    }

    function takedownLands(A) {
      st.pos = A === P ? "top" : "bottom";
      st.roundPts[A.side] += 4;
      lg(`TAKEDOWN ${A.last.toUpperCase()}. ${other(A).last} is on ${pick(["the mat", "their back", "the bottom"], rnd)}.`, A === P ? "win" : "loss");
    }

    function clinchPhase(pT, oT) {
      for (const [A, a, D, d] of [[P, pT, O, oT], [O, oT, P, pT]]) {
        if (a === "dirty") {
          const n = poisson(A.s.slpm * 1.67 * 0.7 * fat(A) * (d === "separate" ? 0.6 : 1) * keyMult(A, a), rnd);
          D.hp -= n * 0.55 * power(A) * hurt(A); st.roundPts[A.side] += n * 0.8 + 1;
          if (n) lg(`${A.last} lands ${n} knee${n === 1 ? "" : "s"} and elbows in the clinch.`);
        }
      }
      const tripP = (A, D, d) => clamp((0.25 + A.s.td15 / 6 - (D.s.tddef - 0.62) * 0.8 + (d === "dirty" ? 0.1 : 0)) * keyMult(A, "trip"), 0.05, 0.85) * fat(A);
      const order = rnd() < 0.5 ? [[P, pT, O, oT], [O, oT, P, pT]] : [[O, oT, P, pT], [P, pT, O, oT]];
      for (const [A, a, D, d] of order) {
        if (a === "trip" && rnd() < tripP(A, D, d)) return takedownLands(A);
        if (a === "trip") lg(`${A.last} looks for the trip; ${D.last} balances.`);
      }
      if (pT === "separate" || oT === "separate") {
        if (rnd() < 0.75) { st.pos = "standing"; lg("They break apart and reset in the center."); }
      }
    }

    function ground(pT, oT) {
      const T = st.pos === "top" ? P : O, B = other(T);
      const tT = T === P ? pT : oT, bT = T === P ? oT : pT;
      if (tT === "standup") { st.pos = "standing"; lg(`${T.last} lets ${B.last} back up.`); return; }
      const ctrl = clamp(T.s.ctrl, 0.03, 0.5);
      if (tT === "gnp") {
        const n = poisson((2.5 + T.s.slpm * 0.7 + ctrl * 12) * fat(T) * (bT === "tieup" ? 0.5 : 1) * keyMult(T, tT), rnd);
        B.hp -= n * 0.75 * power(T) * hurt(T) * Math.sqrt(chin(B)); st.roundPts[T.side] += n * 0.9 + 3;
        lg(`${T.last} postures up -- ${n} shot${n === 1 ? "" : "s"} land from the top.`);
        if (B.hp < 22 && rnd() < 0.35 + (22 - B.hp) / 40) return finish(T, "TKO", "Ground and pound");
      } else if (tT === "sub") {
        st.roundPts[T.side] += 3;
        let p = 0.03 + T.s.sub15 * 0.045 + (1 - B.hp / 100) * 0.1 + (1 - B.stam / 100) * 0.08 + (bT === "getup" ? 0.06 : 0);
        p *= keyMult(T, tT) * (T === O && st.backNow ? 2.5 : 1);
        if (rnd() < clamp(p, 0.02, 0.5)) return finish(T, "Submission", subName(T, bT));
        lg(`${T.last} hunts for a ${pick(["choke", "arm", "the back"], rnd)}; ${B.last} fights it off.`);
        if (rnd() < 0.3) { st.pos = "standing"; lg(`${B.last} scrambles free in the transition.`); return; }
      } else {
        st.roundPts[T.side] += 4 + ctrl * 6; T.stam += 2;
        lg(`${T.last} keeps ${B.last} pinned and banks control time.`);
      }
      if (bT === "getup") {
        let p = 0.28 + (B.s.tddef - 0.62) * 0.8 + (B.stam - T.stam) * 0.003 - ctrl * 0.6;
        p *= ({ hold: 0.6, gnp: 1.1, sub: 1.2 }[tT] || 1) / (isKey(T, tT) ? 1.3 : 1) / (T === O ? boost : 1);
        if (rnd() < clamp(p, 0.06, 0.75)) { st.pos = "standing"; lg(`${B.last} wall-walks back to the feet.`); }
        else lg(`${B.last} tries to stand -- ${T.last} keeps them down.`);
      } else if (bT === "guardsub") {
        st.roundPts[B.side] += 1.5;
        if (rnd() < clamp((0.015 + B.s.sub15 * 0.03 + (1 - T.stam / 100) * 0.04) * (B === O ? boost : 1), 0.01, 0.2)) return finish(B, "Submission", pick(["Triangle Choke", "Armbar", "Guillotine Choke"], rnd));
        lg(`${B.last} attacks off the back; ${T.last} stays safe.`);
      }
    }

    function subName(T, bT) {
      if (/Rousey/.test(T.name)) return "Armbar";
      return bT === "getup" ? "Rear Naked Choke" : pick(["Rear Naked Choke", "Arm-Triangle Choke", "Kimura", "Guillotine Choke", "Armbar"], rnd);
    }

    function endPhase() {
      for (const F of [P, O]) { F.stam = clamp(F.stam, 0, 100); }
      if (!st.over) for (const F of [P, O]) if (F.hp <= 0) finish(other(F), "TKO", "Punches");
      if (st.over) return;
      st.phase++;
      if (st.phase === 3) endRound();
    }

    function endRound() {
      const rp = st.roundPts.p, ro = st.roundPts.o;
      // Three judges, each with their own read on the round.
      const cards = [0, 1, 2].map(() => {
        const dp = rp - ro + (rnd() - 0.5) * 6;
        const big = Math.abs(rp - ro) > 30;
        return dp >= 0 ? [10, big ? 8 : 9] : [big ? 8 : 9, 10];
      });
      st.rounds.push({ round: st.round, pts: { p: Math.round(rp), o: Math.round(ro) }, cards });
      lg(`End of round ${st.round}.`, "bell");
      st.roundPts = { p: 0, o: 0 };
      if (st.round === sc.rounds) return decision();
      st.round++; st.phase = 0; st.pos = "standing";
      for (const F of [P, O]) { F.stam = clamp(F.stam + 28, 0, 100); F.hp = clamp(F.hp + 7, 0, 100); }
    }

    function decision() {
      const totals = [0, 1, 2].map((j) => st.rounds.reduce((acc, r) => [acc[0] + r.cards[j][0], acc[1] + r.cards[j][1]], [0, 0]));
      const pw = totals.filter((t) => t[0] > t[1]).length, ow = totals.filter((t) => t[1] > t[0]).length;
      const kind = pw === 3 || ow === 3 ? "Unanimous" : (pw === 2 && ow === 1) || (ow === 2 && pw === 1) ? "Split" : "Majority";
      st.over = true;
      const cardsTxt = totals.map((t) => `${t[0]}-${t[1]}`).join(", ");
      if (pw === ow) {
        st.result = { winner: "draw", method: "Decision", detail: "Draw", round: sc.rounds, time: "5:00", secs: sc.rounds * 300, cards: cardsTxt };
        lg(`It's a DRAW (${cardsTxt}).`, "bell");
        return;
      }
      const W = pw > ow ? P : O;
      st.result = { winner: W.side, method: "Decision", detail: kind, round: sc.rounds, time: "5:00", secs: sc.rounds * 300, cards: cardsTxt };
      lg(`${W.last.toUpperCase()} WINS by ${kind.toLowerCase()} decision (${cardsTxt}).`, W === P ? "win" : "loss");
    }

    function resolvePending(choice) {
      const pd = st.pending; st.pending = null;
      if (pd.type === "kd_for") {
        if (choice === "swarm") {
          const p = clamp(0.28 + (1 - O.hp / 100) * 0.55 + (power(P) - 1) * 0.15, 0.15, 0.85);
          P.stam -= 12; st.roundPts.p += 4;
          if (rnd() < p) return finish(P, pd.how === "Head Kick" ? "KO" : "TKO", pd.how === "Head Kick" ? "Head Kick" : "Punches");
          lg(`${O.last} survives the storm and ties up. ${P.last} burned a lot of gas.`);
        } else {
          st.roundPts.p += 3; lg(`${P.last} stays composed and lets ${O.last} back up -- the damage is banked.`);
        }
      } else {
        let p = choice === "cover" ? 0.5 + P.hp / 220 + P.stam / 450 : 0.32 + P.hp / 260;
        p -= (power(O) - 1) * 0.12 + (pd.history ? 0.2 : 0);
        if (rnd() > clamp(p, 0.08, 0.95)) return finish(O, pd.how === "Head Kick" ? "KO" : "TKO", pd.how === "Head Kick" ? "Head Kick" : "Punches");
        if (choice === "fire" && rnd() < 0.22 * power(P)) {
          lg(`${P.last} FIRES BACK off the canvas and stuns ${O.last}!`, "win"); O.hp -= 12; st.roundPts.p += 6;
        } else lg(`${P.last} ${choice === "cover" ? "covers up, grabs a leg and survives" : "swings wild and somehow survives"}.`);
      }
      endPhase();
    }

    function play(pT) {
      if (st.over) return;
      st.step++;
      if (st.pending) return resolvePending(pT);
      let oT = aiPick(O);
      st.last = { p: pT, o: oT };
      P.stam -= COST[pT] || 4; O.stam -= COST[oT] || 4;
      if (st.pos === "standing" && trapOn() && rnd() < 0.2) return historyMoment();
      st.backNow = st.backTaken && st.pos === "bottom";
      st.backTaken = false;
      if (st.backNow) { oT = "sub"; st.last.o = "sub"; }
      if (st.pos === "standing") standing(pT, oT);
      else if (st.pos === "clinch") clinchPhase(pT, oT);
      else ground(pT, oT);
      if (st.over) return;
      if (st.pending) return; // knockdown -- the player answers before the phase ends
      endPhase();
    }

    function options() {
      if (st.pending) {
        return st.pending.type === "kd_for"
          ? [{ id: "swarm", name: "Swarm for the finish", desc: "Pour it on. Costs gas if they survive" },
             { id: "patient", name: "Let them up", desc: "Bank the knockdown, stay fresh" }]
          : [{ id: "cover", name: "Cover up and tie up", desc: "Survive first" },
             { id: "fire", name: "Fire back", desc: "Swing off the canvas. Big risk" }];
      }
      return TACTICS[st.pos];
    }

    return { st, play, options, aiPick };
  }

  // Seeded RNG so calibration lands on the same number every page load.
  function seeded(seed) {
    return function () {
      seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  const randomPolicy = (rnd) => (e) => { const o = e.options(); return o[Math.floor(rnd() * o.length)].id; };
  function simulate(sc, boost, n, policy, seed) {
    const rnd = seeded(seed || 7); let w = 0;
    for (let i = 0; i < n; i++) {
      const e = Engine(sc, rnd, boost); let g = 0;
      while (!e.st.over && g++ < 200) e.play((policy || randomPolicy(rnd))(e));
      if (e.st.result.winner === "p") w++;
    }
    return w / n;
  }
  // Find the opponent boost at which a player clicking at random wins about
  // TARGET of the time -- the real stats decide HOW the fight goes, this
  // decides how hard it is. Good calls (and avoiding history's mistake) are
  // what move you above it.
  const TARGET = 0.3;
  function calibrate(sc) {
    let lo = 0.4, hi = 12;
    for (let i = 0; i < 9; i++) {
      const mid = Math.sqrt(lo * hi);
      if (simulate(sc, mid, 300) > TARGET) lo = mid; else hi = mid;
    }
    sc._boost = Math.sqrt(lo * hi);
    return sc._boost;
  }

  window.RH = { Engine, TACTICS, NAME, clock, last, calibrate, simulate, seeded };
})();

/* ---------------- UI ---------------- */
(function () {
  "use strict";
  if (typeof document === "undefined" || !document.getElementById("rh-app")) return;
  const DATA = window.GAMES_DATA;
  const app = document.getElementById("rh-app");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const year = (d) => d.slice(0, 4);
  const STORE = "rh-results-v1";
  const loadDone = () => { try { return JSON.parse(localStorage.getItem(STORE)) || {}; } catch (e) { return {}; } };
  const saveDone = (id, grade) => {
    try {
      const d = loadDone(); const rank = { rewritten: 3, closer: 2, repeated: 1 };
      if (!d[id] || rank[grade] > rank[d[id]]) d[id] = grade;
      localStorage.setItem(STORE, JSON.stringify(d));
    } catch (e) { /* storage blocked -- progress just isn't remembered */ }
  };
  const histLine = (sc) => {
    const h = sc.history;
    const how = /Decision/.test(h.method) ? h.method : `${h.method.replace("KO/TKO", "KO/TKO")}${h.detail ? " · " + h.detail : ""}`;
    return /Decision/.test(h.method) ? `${sc.opp.name} by ${how}` : `${sc.opp.name} by ${how}, R${h.round} ${h.time}`;
  };
  const ht = (i) => (i ? `${Math.floor(i / 12)}'${Math.round(i % 12)}"` : "--");

  function menu() {
    const done = loadDone();
    const n = Object.values(done).filter((g) => g === "rewritten").length;
    app.innerHTML = `
      <div class="rh-intro">
        <p>Pick a fight history remembers. You take the losing corner and call every exchange. The opponent fights the way they really did that night. Can you change the result?</p>
        <div class="rh-progress mono">${n} / ${DATA.scenarios.length} rewritten</div>
      </div>
      <div class="rh-grid">${DATA.scenarios.map((sc) => `
        <button class="rh-card${done[sc.id] ? " is-" + done[sc.id] : ""}" data-id="${sc.id}">
          <span class="rh-card-top mono">${esc(sc.event)} · ${year(sc.date)}${done[sc.id] ? `<span class="rh-badge">${{ rewritten: "Rewritten", closer: "Closer", repeated: "Tried" }[done[sc.id]]}</span>` : ""}</span>
          <span class="rh-card-names display">${esc(sc.player.name)} <em>vs</em> ${esc(sc.opp.name)}</span>
          <span class="rh-card-hist">History: ${esc(histLine(sc))}</span>
        </button>`).join("")}
      </div>`;
    app.querySelectorAll(".rh-card").forEach((b) => b.addEventListener("click", () => brief(DATA.scenarios.find((s) => s.id === b.dataset.id))));
  }

  function brief(sc) {
    if (!sc._boost) RH.calibrate(sc);
    const p = sc.player, o = sc.opp, ps = p.stats, os = o.stats;
    const row = (label, a, b, fmt, high = true) => {
      const better = a == null || b == null ? 0 : (high ? a - b : b - a);
      return `<tr><td class="${better > 0 ? "rh-up" : ""}">${a == null ? "--" : fmt(a)}</td><th>${label}</th><td class="${better < 0 ? "rh-up" : ""}">${b == null ? "--" : fmt(b)}</td></tr>`;
    };
    const f1 = (x) => x.toFixed(2), pc = (x) => Math.round(x * 100) + "%";
    app.innerHTML = `
      <button class="rh-back" data-act="menu">&larr; All fights</button>
      <div class="rh-brief">
        <div class="fc-eyebrow">${esc(sc.event_full)} · ${esc(sc.date)} · ${esc(sc.weightclass)}</div>
        <h2 class="display rh-title"><span class="rh-you">${esc(p.name)}</span> <em>vs</em> <span class="rh-them">${esc(o.name)}</span></h2>
        <div class="rh-history"><span class="rh-label">What happened</span> ${esc(histLine(sc))}</div>
        <p class="rh-story">${esc(sc.story)}</p>
        <table class="rh-tape mono">
          <thead><tr><td class="rh-you">You</td><th>Walking in</th><td class="rh-them">Them</td></tr></thead>
          ${row("UFC record", p.rec.w + p.rec.l ? `${p.rec.w}-${p.rec.l}` : "debut", o.rec.w + o.rec.l ? `${o.rec.w}-${o.rec.l}` : "debut", (x) => x, true).replace(/rh-up/g, "")}
          ${row("Age", p.age, o.age, (x) => x, false).replace(/rh-up/g, "")}
          ${row("Height", p.height, o.height, ht)}
          ${row("Reach", p.reach, o.reach, (x) => x + '"')}
          ${row("Strikes landed / min", ps.slpm, os.slpm, f1)}
          ${row("Strikes absorbed / min", ps.sapm, os.sapm, f1, false)}
          ${row("Strike defense", ps.def, os.def, pc)}
          ${row("Takedowns / 15 min", ps.td15, os.td15, f1)}
          ${row("Takedown defense", ps.tddef, os.tddef, pc)}
          ${row("Sub attempts / 15 min", ps.sub15, os.sub15, f1)}
        </table>
        <p class="rh-note">Stats are each fighter's UFC numbers going into this fight. ${esc(o.name.split(" ").pop())}'s are leaned toward how they actually fought that night.</p>
        <button class="rh-go" data-act="fight">Take the fight &rarr;</button>
      </div>`;
    app.querySelector('[data-act="menu"]').onclick = menu;
    app.querySelector('[data-act="fight"]').onclick = () => fight(sc);
    window.scrollTo({ top: app.offsetTop - 60 });
  }

  function fight(sc) {
    const eng = RH.Engine(sc);
    const st = eng.st;
    let shownRound = 1;
    const render = () => {
      const P = st.P, O = st.O;
      const bar = (v, cls) => `<div class="rh-bar ${cls}"><span style="width:${Math.max(0, Math.min(100, v))}%"></span></div>`;
      const opts = st.over ? [] : eng.options();
      const posTxt = st.pending ? (st.pending.type === "kd_for" ? "They're hurt!" : "You're hurt!")
        : { standing: "On the feet", clinch: "Clinch", top: "You're on top", bottom: "You're on your back" }[st.pos];
      const secsLeft = 300 - st.phase * 100;
      app.innerHTML = `
        <div class="rh-fight">
          <div class="rh-hud">
            <div class="rh-side"><div class="rh-name rh-you display">${esc(P.last)}</div>
              ${bar(P.hp, "hp")}${bar(P.stam, "gas")}</div>
            <div class="rh-clock"><div class="mono rh-rd">R${st.round}/${sc.rounds}</div><div class="mono rh-time">${RH.clock(st.over ? 0 : secsLeft)}</div></div>
            <div class="rh-side rh-right"><div class="rh-name rh-them display">${esc(O.last)}</div>
              ${bar(O.hp, "hp")}${bar(O.stam, "gas")}</div>
          </div>
          <div class="rh-legend mono"><span>Health</span><span>Gas</span></div>
          <div class="rh-pos${st.pending ? " is-alert" : ""}">${esc(posTxt)}</div>
          ${st.over ? "" : `<div class="rh-opts">${opts.map((t) => `
            <button class="rh-opt" data-t="${t.id}"><span class="rh-opt-name">${esc(t.name)}</span><span class="rh-opt-desc">${esc(t.desc)}</span></button>`).join("")}</div>`}
          <div class="rh-feed" id="rh-feed">${feed(st.log)}</div>
        </div>`;
      app.querySelectorAll(".rh-opt").forEach((b) => (b.onclick = () => {
        eng.play(b.dataset.t);
        if (st.over) return result(sc, st);
        if (st.round !== shownRound) { shownRound = st.round; return between(); }
        render();
      }));
    };
    const between = () => {
      const r = st.rounds[st.rounds.length - 1];
      const won = r.cards.filter((c) => c[0] > c[1]).length;
      app.innerHTML = `
        <div class="rh-between">
          <div class="fc-eyebrow">End of round ${r.round}</div>
          <h3 class="display">${won >= 2 ? "You probably took that one" : "That round likely went to " + esc(st.O.last)}</h3>
          <div class="mono rh-cards">Judges: ${r.cards.map((c) => `${c[0]}-${c[1]}`).join(" · ")}</div>
          <div class="rh-corner">${corner(st)}</div>
          <button class="rh-go">Round ${st.round} &rarr;</button>
        </div>`;
      app.querySelector(".rh-go").onclick = render;
    };
    render();
    window.scrollTo({ top: app.offsetTop - 60 });
  }

  // Newest phase on top, each phase's own lines in order.
  function feed(log) {
    const groups = [];
    log.forEach((l) => { if (!groups.length || groups[groups.length - 1][0].step !== l.step) groups.push([]); groups[groups.length - 1].push(l); });
    return groups.reverse().map((g, i) => `<div class="rh-phase${i === 0 ? " is-new" : ""}">${g.map((l) =>
      `<div class="rh-line ${l.cls}"><span class="mono">R${l.round} ${l.t}</span> ${esc(l.text)}</div>`).join("")}</div>`).join("");
  }

  function corner(st) {
    const P = st.P, O = st.O;
    if (P.hp < 40) return "Your corner: \"You're hurt. Tie up, slow it down, get your legs back.\"";
    if (P.stam < 45) return "Your corner: \"Breathe. You're gassing -- pick your shots.\"";
    if (O.hp < 45) return `Your corner: "${O.last} is fading. Go get it."`;
    const lost = st.rounds.filter((r) => r.cards.filter((c) => c[0] > c[1]).length < 2).length;
    if (lost >= Math.ceil(st.rounds.length / 2) + 0 && lost > 0) return "Your corner: \"You're behind. Something has to change.\"";
    return "Your corner: \"Good round. Stay smart, don't give them what they want.\"";
  }

  function result(sc, st) {
    const r = st.result, h = sc.history;
    const won = r.winner === "p";
    let grade = won ? "rewritten" : "repeated";
    if (!won && (r.secs > h.secs || (r.method === "Decision" && !/Decision/.test(h.method)) || r.winner === "draw")) grade = "closer";
    saveDone(sc.id, grade);
    const yours = r.winner === "draw" ? `Draw (${r.cards})`
      : `${(won ? st.P : st.O).name} by ${r.method}${r.detail ? " · " + r.detail : ""}${r.method === "Decision" ? ` (${r.cards})` : `, R${r.round} ${r.time}`}`;
    const head = { rewritten: "History rewritten", closer: "Closer than history", repeated: "History repeats" }[grade];
    const sub = { rewritten: `${st.P.last} gets the win that never happened.`,
                  closer: "Still a loss -- but you lasted longer than the real thing.",
                  repeated: "Same story, different night. Run it back?" }[grade];
    const real = sc.real_rounds.map((x) => `<tr><td>R${x.round}</td><td>${x.p.sig}</td><td>${x.p.td}</td><td>${x.p.kd}</td><td>${x.o.sig}</td><td>${x.o.td}</td><td>${x.o.kd}</td></tr>`).join("");
    const share = `${head.toUpperCase()}: I took ${sc.player.name}'s corner at ${sc.event} (${year(sc.date)}). Real result: ${histLine(sc)}. Mine: ${yours}. callthecard.com/games/rewrite-history/`;
    app.innerHTML = `
      <div class="rh-result is-${grade}">
        <div class="fc-eyebrow">${esc(sc.event)} · ${year(sc.date)}</div>
        <h2 class="display rh-verdict">${head}</h2>
        <p class="rh-sub">${esc(sub)}</p>
        <div class="rh-compare">
          <div><span class="rh-label">History</span>${esc(histLine(sc))}</div>
          <div><span class="rh-label">Your night</span>${esc(yours)}</div>
        </div>
        <div class="rh-actions">
          <button class="rh-go" data-act="again">Run it back</button>
          <button class="rh-ghost" data-act="menu">Another fight</button>
          <button class="rh-ghost" data-act="share">Copy result</button>
        </div>
        <details class="rh-real"><summary>What really happened, round by round</summary>
          <table class="mono"><thead><tr><th></th><th colspan="3">${esc(sc.player.name.split(" ").pop())}</th><th colspan="3">${esc(sc.opp.name.split(" ").pop())}</th></tr>
          <tr><th></th><th>Sig</th><th>TD</th><th>KD</th><th>Sig</th><th>TD</th><th>KD</th></tr></thead><tbody>${real}</tbody></table>
        </details>
        <details class="rh-real"><summary>Your fight, play by play</summary>
          <div class="rh-feed">${st.log.map((l) => `<div class="rh-line ${l.cls}"><span class="mono">R${l.round} ${l.t}</span> ${esc(l.text)}</div>`).join("")}</div>
        </details>
      </div>`;
    app.querySelector('[data-act="again"]').onclick = () => fight(sc);
    app.querySelector('[data-act="menu"]').onclick = menu;
    app.querySelector('[data-act="share"]').onclick = (e) => {
      const done = () => (e.target.textContent = "Copied");
      if (navigator.clipboard) navigator.clipboard.writeText(share).then(done, () => (e.target.textContent = "Couldn't copy"));
    };
    window.scrollTo({ top: app.offsetTop - 60 });
  }

  menu();
})();
