/* Rewrite History -- a daily MMA corner game.

   Each spot is a real moment from a real five-round UFC fight, played from
   the LOSER's corner: it starts at the bell of the round where history
   turned, with the real rounds before it already banked on the cards and in
   the fighters' legs. Every 30 seconds you read the opponent's look and make
   the call. Before the result is shown, the game plays the rest of the fight
   out hundreds of times for every call you had and grades yours against the
   best one -- a good call that didn't work is still a good call.

   Both fighters use the numbers they carried INTO that fight
   (src/build_games_data.py). The engine is pure (no DOM) so it can be
   balance-tested by simulation; the UI sits below it. */
(function () {
  "use strict";

  const S_KEYS = ["slpm", "sapm", "acc", "def", "td15", "tdacc", "tddef", "sub15", "ctrl", "kd15", "leg", "clinch"];
  const DT = 30, RS = 300;
  const clamp = (x, lo, hi) => (x < lo ? lo : x > hi ? hi : x);
  const lastName = (n) => n.split(" ").filter((w) => !/^(jr\.?|sr\.?|ii|iii|iv)$/i.test(w)).pop();
  const clock = (secs) => `${Math.floor(secs / 60)}:${String(Math.floor(secs % 60)).padStart(2, "0")}`;

  function seeded(seed) {
    let a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function hashStr(str) {
    let h = 2166136261;
    for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
    return h >>> 0;
  }
  function poisson(lam, rnd) {
    if (lam <= 0) return 0;
    if (lam > 12) return Math.max(0, Math.round(lam + Math.sqrt(lam) * (rnd() + rnd() + rnd() - 1.5) * 2));
    const L = Math.exp(-lam); let k = 0, p = 1;
    do { k++; p *= rnd(); } while (p > L);
    return k - 1;
  }

  // ---------- calls ----------
  // Sets: 0 standing, 1 clinch, 2 on top, 3 on bottom, 4 you scored a
  // knockdown, 5 you got knocked down.
  const SETS = [
    [{ id: "pressure", name: "Pressure", desc: "Walk them down, high volume" },
     { id: "counter", name: "Counter", desc: "Stay patient, make them miss" },
     { id: "kicks", name: "Kicks", desc: "Chop the legs from range" },
     { id: "swing", name: "Swing big", desc: "Load up for the knockout. Risky" },
     { id: "shoot", name: "Shoot", desc: "Change levels for the takedown" },
     { id: "clinch", name: "Clinch", desc: "Close the distance, tie up" },
     { id: "circle", name: "Circle out", desc: "Move and stay safe. Gives up the round" }],
    [{ id: "dirty", name: "Knees & elbows", desc: "Hurt them in close" },
     { id: "trip", name: "Trip", desc: "Drag it to the mat" },
     { id: "separate", name: "Break away", desc: "Back to open space" },
     { id: "stall", name: "Lean on them", desc: "Pin them to the fence, bank control" }],
    [{ id: "gnp", name: "Ground & pound", desc: "Posture up and let the hands go" },
     { id: "sub", name: "Hunt the sub", desc: "Chase a finish. They may scramble" },
     { id: "hold", name: "Control", desc: "Pin them, bank the round" },
     { id: "standup", name: "Let them up", desc: "Back to the feet" }],
    [{ id: "getup", name: "Get up", desc: "Wall-walk back to the feet" },
     { id: "guardsub", name: "Attack from guard", desc: "Threaten a sub off your back" },
     { id: "tieup", name: "Tie up", desc: "Hold on, smother the shots" }],
    [{ id: "swarm", name: "Swarm", desc: "Pour it on for the finish" },
     { id: "patient", name: "Let them up", desc: "Bank the knockdown, stay fresh" }],
    [{ id: "cover", name: "Cover up", desc: "Shell, grab a leg, survive" },
     { id: "fire", name: "Fire back", desc: "Swing off the canvas. Big risk" }],
  ];
  const COST = [[3.1, 1.3, 2.1, 3.4, 3.4, 2.5, 0.8], [2.5, 2.5, 1.3, 1.3], [2.5, 2.5, 1.3, 0.4], [2.9, 2.1, 0.8], [5, 0], [1.4, 2.8]];
  const VOL = [1.2, 0.75, 0.95, 0.75, 0.3, 0.45, 0.4];
  const DMG = [1.0, 1.3, 0.85, 1.9, 0.5, 0.8, 0.6];
  // Standing edge of call a over call b. Counter beats the forward stuff,
  // kicks beat waiting, pressure crowds kickers and cuts off movers,
  // shooting under a big swing is the classic level change.
  const EDGE = Array.from({ length: 7 }, () => new Float64Array(7));
  const pair = (a, b, v) => { EDGE[a][b] = v; EDGE[b][a] = -v; };
  pair(1, 0, 0.5); pair(1, 3, 0.8); pair(2, 1, 0.5); pair(0, 2, 0.4); pair(3, 0, 0.25); pair(3, 2, 0.35);
  pair(4, 0, 0.45); pair(4, 3, 0.75); pair(1, 4, 0.35); pair(4, 2, 0.25); pair(4, 5, 0.1); pair(5, 2, 0.45);
  pair(5, 3, 0.3); pair(5, 0, 0.1); pair(1, 5, 0.2); pair(0, 6, 0.35); pair(2, 6, 0.2); pair(6, 3, 0.5);
  pair(6, 4, 0.3); pair(6, 1, 0.15);

  // What the opponent's intended call looks like from your corner.
  const LOOKS = [
    [["Pressing forward", "cutting off the cage"], ["Sitting on the counter", "waiting for you to lead"],
     ["Kicking from range", "chopping at the lead leg"], ["Loading up", "looking for one big shot"],
     ["Changing levels", "hunting a takedown"], ["Closing the distance", "wants to tie you up"],
     ["Circling away", "running out the clock"]],
    [["Working inside", "knees and elbows"], ["Hunting the trip", "hips in tight"],
     ["Pushing off", "trying to break free"], ["Leaning on you", "pinning you to the fence"]],
    [["Postured up", "ground and pound coming"], ["Hunting a submission", "isolating an arm, looking for the back"],
     ["Pinning you down", "heavy hips, killing the clock"], ["Backing off", "letting you up"]],
    [["Building to the fence", "trying to wall-walk up"], ["Active guard", "fishing for a submission"],
     ["Tied up tight", "smothering, stalling"]],
  ];
  const HIST_LOOK = {
    kick: ["Setting up the head kick", "feinting low, eyes high"],
    counter: ["Sitting on the counter", "waiting to time you coming in"],
    swing: ["Sitting down on the power shot", "loading the big right hand"],
    shoot: ["Changing levels", "hunting the takedown"],
  };

  // ---------- spot setup ----------
  function prepF(f) {
    const s = {}; S_KEYS.forEach((k, i) => (s[k] = f.s[i]));
    const n = f.w + f.l;
    return {
      name: f.n, last: lastName(f.n), age: f.a, h: f.h, rc: f.rc, w: f.w, l: f.l, kl: f.kl, s,
      pow: Math.sqrt(clamp(s.kd15 / 0.25, 0.4, 3)), defF: Math.sqrt(clamp((1 - s.def) / 0.45, 0.5, 1.8)),
      chin0: 1 + 2.2 * (f.kl / Math.max(n, 4)),
    };
  }

  function prepSpot(raw) {
    const P = prepF(raw.p), O = prepF(raw.o), h = raw.h;
    const dec = /Decision/.test(h.m), sub = /Submission/.test(h.m), ko = !dec && !sub;
    const r0 = dec ? raw.n : h.r;
    const cards = [0, 0, 0, 0, 0, 0], prior = [];
    let hpP = 100, hpO = 100;
    for (let i = 0; i < r0 - 1; i++) {
      const x = raw.rr[i]; if (!x) continue;
      const [ps, ptd, pkd, pct, phd, os, otd, okd, oct, ohd] = x;
      // Our estimate of how the judges saw it (the real per-round cards
      // aren't in the data for most fights).
      const pp = ps + 9 * pkd + 4 * ptd + pct / 30, op = os + 9 * okd + 4 * otd + oct / 30;
      const big = Math.abs(pp - op) > 35;
      const sc = pp >= op ? [10, big ? 8 : 9] : [big ? 8 : 9, 10];
      for (let j = 0; j < 3; j++) { cards[2 * j] += sc[0]; cards[2 * j + 1] += sc[1]; }
      prior.push({ r: i + 1, cp: sc[0], co: sc[1], sp: ps, so: os, kp: pkd, ko: okd, tp: ptd, to: otd, real: true });
      hpP = Math.min(100, hpP - (ohd * 0.6 + (os - ohd) * 0.3 + okd * 12) + 7);
      hpO = Math.min(100, hpO - (phd * 0.6 + (ps - phd) * 0.3 + pkd * 12) + 7);
    }
    const margin = cards[0] - cards[1];
    const kick = ko && /Kick/i.test(h.dt || "");
    let hTac = -1;
    if (sub) hTac = 4;
    else if (kick) hTac = 2;
    else if (ko) hTac = O.s.def >= 0.58 || O.s.kd15 < 0.4 ? 1 : 3;
    const k = {
      raw, P, O, n: raw.n, r0, cards0: cards, prior, margin,
      kind: margin < 0 ? "behind" : margin > 0 ? "ahead" : "even",
      hp0p: clamp(hpP, 30, 100), hp0o: clamp(hpO, 30, 100), st0: 100 - 3 * (r0 - 1),
      dec, sub, ko, kick, hr: h.r, hs: h.s - (h.r - 1) * RS, hTac,
      histKey: sub ? "shoot" : kick ? "kick" : hTac === 1 ? "counter" : "swing",
    };
    setBoost(k, 1);
    return k;
  }
  function setBoost(k, b) { k.boost = b; k.bv = Math.pow(b, 0.35); k.bd = Math.pow(b, 0.65); k.bs = Math.sqrt(b); }

  function initState(k, rnd) {
    const s = {
      r: k.r0, t: 0, pos: 0, ph: k.hp0p, oh: k.hp0o, ps: k.st0, os: k.st0, rp: 0, ro: 0,
      c: k.cards0.slice(), pend: 0, hist: 0, how: "", look: 0, over: 0, win: 0, meth: "", det: "", er: 0, et: 0,
      sp: 0, so: 0, tp: 0, to: 0, kp: 0, ko: 0, rounds: [],
    };
    s.look = sample(weights(s, k, 1), rnd);
    return s;
  }
  const clone = (s) => { const c = Object.assign({}, s); c.c = s.c.slice(); c.rounds = s.rounds.slice(); return c; };

  // Is this the stretch of the round where it really ended?
  const trapNow = (s, k) => k.hTac >= 0 && s.r === k.hr && s.t >= k.hs - 45 && s.t <= k.hs + 20;

  function setFor(s, side) {
    if (side === 0 && s.pend) return 3 + s.pend;
    return side === 0 ? s.pos : [0, 1, 3, 2][s.pos];
  }

  // How a fighter with these habits tends to call it here. This is the
  // "typical corner": what the rollouts use for both fighters and what
  // your call is compared against.
  const W = new Float64Array(8);
  function weights(s, k, side) {
    const F = side ? k.O : k.P, S = F.s, set = setFor(s, side);
    const myHp = side ? s.oh : s.ph, foeHp = side ? s.ph : s.oh;
    let m = (s.c[0] - s.c[1]) + (s.c[2] - s.c[3]) + (s.c[4] - s.c[5]) + (s.rp - s.ro) / 12;
    if (side) m = -m;
    const finalRd = s.r === k.n, late = s.r >= k.n - 1;
    let n;
    switch (set) {
      case 0:
        W[0] = S.slpm / 3.5; W[1] = 0.9 * S.def / 0.55; W[2] = 0.4 + S.leg * 4; W[3] = 0.5 * S.kd15 / 0.25;
        W[4] = 0.9 * S.td15 / 1.4; W[5] = 0.3 + S.clinch * 2 + S.ctrl * 1.5; W[6] = 0.2;
        if (late && m < 0) { W[3] *= 1.6; W[0] *= 1.4; W[6] *= 0.2; }
        if (finalRd && m > 1) { W[6] *= 4; W[1] *= 1.3; W[3] *= 0.5; W[4] *= 1.2; }
        if (myHp < 40) { W[5] *= 1.6; W[4] *= 1.3; W[3] *= 0.6; W[6] *= 1.5; }
        if (foeHp < 35) { W[0] *= 1.6; W[3] *= 1.5; W[6] *= 0.3; }
        n = 7; break;
      case 1:
        W[0] = (S.slpm / 3.5) * (0.5 + S.clinch * 3); W[1] = S.td15 / 1.4; W[2] = 0.5; W[3] = 0.3 + S.ctrl * 2;
        if (finalRd && m > 1) W[3] *= 2;
        n = 4; break;
      case 2:
        W[0] = S.slpm / 3.5; W[1] = S.sub15 / 0.5; W[2] = S.ctrl / 0.12; W[3] = 0.1;
        if (foeHp < 40) W[0] *= 1.8;
        if (finalRd && m > 1) W[2] *= 2;
        n = 4; break;
      case 3:
        W[0] = 1.2 * S.tddef / 0.62; W[1] = 0.4 * S.sub15 / 0.5; W[2] = 0.5;
        n = 3; break;
      case 4: W[0] = 1.5; W[1] = 0.6; n = 2; break;
      default: W[0] = 1.2; W[1] = 0.5; n = 2;
    }
    // History pushes back: in the round it happened, the opponent leans on
    // the weapon that really ended it -- hard, in the moments it did.
    if (side === 1 && k.hTac >= 0 && s.r === k.hr) {
      const hot = trapNow(s, k);
      if (set === 0) W[k.hTac] *= hot ? 6 : 1.6;
      else if (set === 2 && k.sub) W[1] *= hot ? 3 : 1.5;
      else if (set === 1 && k.sub) W[1] *= 2;
    }
    for (let i = 0; i < n; i++) if (W[i] < 0.02) W[i] = 0.02;
    return n;
  }
  function sample(n, rnd) {
    let tot = 0; for (let i = 0; i < n; i++) tot += W[i];
    let r = rnd() * tot;
    for (let i = 0; i < n; i++) { r -= W[i]; if (r <= 0) return i; }
    return n - 1;
  }

  // ---------- one 30-second exchange ----------
  function step(s, k, pc, rnd, L) {
    if (s.pend) return pending(s, k, pc, rnd, L);
    const oSet = setFor(s, 1), pSet = s.pos;
    const oc = rnd() < 0.85 ? s.look : sample(weights(s, k, 1), rnd);
    s.ps -= COST[pSet][pc]; s.os -= COST[oSet][oc];
    if (L) { L.pc = SETS[pSet][pc].id; L.oc = SETS[oSet][oc].id; }
    if (s.pos === 0) standing(s, k, pc, oc, rnd, L);
    else if (s.pos === 1) clinch(s, k, pc, oc, rnd, L);
    else ground(s, k, pc, oc, rnd, L);
    tail(s, k, rnd, L, s.pend ? 15 : DT);
  }

  function tail(s, k, rnd, L, secs) {
    if (s.over) return;
    s.ps = clamp(s.ps, 0, 100); s.os = clamp(s.os, 0, 100);
    if (s.ph <= 0) return finish(s, k, 1, "KO/TKO", "Punches", rnd, L);
    if (s.oh <= 0) return finish(s, k, 0, "KO/TKO", "Punches", rnd, L);
    s.t += secs;
    if (s.pend) return;
    if (s.t >= RS) endRound(s, k, rnd, L);
    if (!s.over) s.look = sample(weights(s, k, 1), rnd);
  }

  const fat = (st) => 0.6 + 0.4 * st / 100;
  const chin = (F, hp) => F.chin0 + 0.6 * (1 - hp / 100);
  const say = (L, text, cls) => { if (L) L.lines.push({ text, cls: cls || "" }); };
  const head = (L, text, tone) => { if (L && !L.headSet) { L.head = text; L.tone = tone || ""; L.headSet = true; } };

  function strike(s, k, A, a, d, rnd) {
    const F = A ? k.O : k.P, D = A ? k.P : k.O;
    let E = EDGE[a][d];
    const trap = A === 1 && a === k.hTac && trapNow(s, k);
    if (trap) E += 0.5;
    const lam = F.s.slpm * (DT / 60) * VOL[a] * fat(A ? s.os : s.ps) * (1 + 0.6 * E) * D.defF * (A ? k.bv : 1);
    const landed = poisson(lam > 0 ? lam : 0, rnd);
    const dHp = A ? s.ph : s.oh;
    const c = chin(D, dHp);
    const dmg = landed * DMG[a] * 0.62 * F.pow * (A ? k.bd : 1) * (0.85 + 0.3 * rnd()) * Math.sqrt(c);
    if (A) s.ph -= dmg; else s.oh -= dmg;
    let pkd = 0.0055 * DMG[a] * F.pow * c * (1 + 1.5 * (E > 0 ? E : 0)) * (A ? k.boost : 1);
    if (trap) pkd *= 4;
    const kd = landed > 0 && rnd() < 1 - Math.pow(1 - Math.min(pkd, 0.9), landed);
    const pts = landed * (0.6 + 0.4 * DMG[a]) + (kd ? 9 : 0);
    if (A) { s.ro += pts; s.so += landed; } else { s.rp += pts; s.sp += landed; }
    return { landed, kd, E, trap };
  }

  const VERBS = [
    ["marches forward behind combinations", "backs {D} up with volume"],
    ["times {D} coming in", "makes {D} miss and pays it back"],
    ["chops the lead leg", "snaps kicks from the outside"],
    ["loads up and lets it fly", "throws heat"],
    ["mixes in strikes on the way in", "feints the shot and punches"],
    ["digs to the body in close", "works short shots on the way in"],
    ["pot-shots on the move", "picks a shot while circling"],
  ];
  const pickv = (arr, rnd) => arr[Math.floor(rnd() * arr.length)];

  function standing(s, k, pc, oc, rnd, L) {
    const P = k.P, O = k.O;
    const rp = strike(s, k, 0, pc, oc, rnd), ro = strike(s, k, 1, oc, pc, rnd);
    if (L) {
      for (const [F, D, r, t] of [[P, O, rp, pc], [O, P, ro, oc]]) {
        if (r.landed) say(L, `${F.last} ${pickv(VERBS[t], rnd).replace("{D}", D.last)}: ${r.landed} landed.`);
      }
      if (!rp.landed && !ro.landed) say(L, "Feints and footwork, nothing clean lands.");
    }
    if (ro.kd && (!rp.kd || rnd() < 0.5)) {
      s.ph -= ro.trap ? 22 : 14; s.pend = 2; s.hist = ro.trap ? 1 : 0; s.how = oc === 2 ? "Head Kick" : "Punch"; s.ko++;
      head(L, `${O.last} drops ${P.last}!`, "bad");
      say(L, `${O.last.toUpperCase()} DROPS ${P.last.toUpperCase()} with ${oc === 2 ? "a kick upstairs" : pickv(["a short counter", "a clean right hand", "a left hook"], rnd)}!${ro.trap ? ` This is how it went in ${k.raw.d.slice(0, 4)}.` : ""}`, "loss");
      return;
    }
    if (rp.kd) {
      s.oh -= 14; s.pend = 1; s.how = pc === 2 ? "Head Kick" : "Punch"; s.kp++;
      head(L, `${P.last} drops ${O.last}!`, "good");
      say(L, `${P.last.toUpperCase()} DROPS ${O.last.toUpperCase()}! ${O.last} is hurt.`, "win");
      return;
    }
    // Takedowns, then clinch entries.
    const tdP = (A, a, d) => {
      const F = A ? O : P, D = A ? P : O;
      const trapSub = A === 1 && k.sub && trapNow(s, k);
      return clamp(F.s.tdacc * (1 - D.s.tddef) * 2.0 * (1 + 0.8 * EDGE[a][d]) * fat(A ? s.os : s.ps) * (A ? k.bv : 1) * (trapSub ? 1.4 : 1), 0.04, 0.88);
    };
    if (pc === 4 && oc === 4) {
      say(L, "Both fighters shoot at once. A scramble.");
      const pp = P.s.tdacc * (1 - O.s.tddef), po = O.s.tdacc * (1 - P.s.tddef) * k.bv;
      if (rnd() < 0.55) return tdLands(s, k, rnd() < pp / (pp + po || 1) ? 0 : 1, rnd, L);
      head(L, "A scramble, back to the feet"); say(L, "They come up separated.");
      return;
    }
    for (const [A, a, d] of [[0, pc, oc], [1, oc, pc]]) {
      if (a !== 4) continue;
      if (rnd() < tdP(A, a, d)) return tdLands(s, k, A, rnd, L);
      const F = A ? O : P, D = A ? P : O;
      if (A) s.os -= 1.5; else s.ps -= 1.5;
      say(L, `${F.last} shoots; ${D.last} ${pickv(["sprawls and stuffs it", "stays on the feet", "shrugs it off at the fence"], rnd)}.`);
      // Shooting into a counter-puncher or a big swing gets you hit on the way in.
      if (d === 1 || d === 3) {
        const C = A ? P : O, n = 1 + poisson(1.2, rnd), hp = A ? s.oh : s.ph;
        const dmg = n * DMG[d] * 0.62 * C.pow * (A ? 1 : k.bd) * Math.sqrt(chin(F, hp));
        if (A) { s.oh -= dmg; s.rp += n + 2; s.sp += n; } else { s.ph -= dmg; s.ro += n + 2; s.so += n; }
        say(L, `${C.last} ${d === 1 ? "times the shot with a counter" : "catches them coming in"}: ${n} landed.`);
        const pk = 0.03 * DMG[d] * C.pow * chin(F, hp) * (A ? 1 : k.boost);
        if (rnd() < pk) {
          if (A) { s.oh -= 14; s.pend = 1; s.kp++; s.how = "Punch"; head(L, `${P.last} drops ${O.last}!`, "good"); say(L, `${P.last.toUpperCase()} DROPS ${O.last.toUpperCase()} on the way in!`, "win"); }
          else { s.ph -= 14; s.pend = 2; s.hist = 0; s.ko++; s.how = "Punch"; head(L, `${O.last} drops ${P.last}!`, "bad"); say(L, `${O.last.toUpperCase()} DROPS ${P.last.toUpperCase()} on the way in!`, "loss"); }
          return;
        }
      }
    }
    for (const [A, a, d] of [[0, pc, oc], [1, oc, pc]]) {
      if (a === 5 && rnd() < clamp(0.5 + 0.3 * EDGE[a][d], 0.2, 0.9)) {
        s.pos = 1;
        const F = A ? O : P;
        head(L, `${F.last} ties up on the fence`, A ? "bad" : "");
        say(L, `${F.last} closes the distance and ties up against the fence.`);
        return;
      }
    }
    // Ring generalship: running from pressure costs you with the judges.
    if (pc === 6 && oc === 0) s.ro += 1.5;
    if (oc === 6 && pc === 0) s.rp += 1.5;
    if (L && !L.headSet) {
      const a = rp.landed, b = ro.landed;
      head(L, a === b ? `Even exchange, ${a}-${b}` : a > b ? `${P.last} wins the exchange, ${a}-${b}` : `${O.last} wins the exchange, ${b}-${a}`,
        a > b ? "good" : a < b ? "bad" : "");
    }
  }

  function tdLands(s, k, A, rnd, L) {
    s.pos = A ? 3 : 2;
    if (A) { s.ro += 4; s.to++; } else { s.rp += 4; s.tp++; }
    const F = A ? k.O : k.P, D = A ? k.P : k.O;
    head(L, `Takedown ${F.last}`, A ? "bad" : "good");
    say(L, `TAKEDOWN ${F.last.toUpperCase()}. ${D.last} is on ${pickv(["the mat", "their back", "the bottom"], rnd)}.`, A ? "loss" : "win");
  }

  function clinch(s, k, pc, oc, rnd, L) {
    const P = k.P, O = k.O;
    for (const [A, a, d] of [[0, pc, oc], [1, oc, pc]]) {
      const F = A ? O : P;
      if (a === 0) {
        const n = poisson(F.s.slpm * 0.5 * 0.7 * fat(A ? s.os : s.ps) * (d === 2 ? 0.6 : 1) * (A ? k.bv : 1), rnd);
        const dmg = n * 0.55 * F.pow * (A ? k.bd : 1);
        if (A) { s.ph -= dmg; s.ro += n * 0.8 + 0.3; s.so += n; } else { s.oh -= dmg; s.rp += n * 0.8 + 0.3; s.sp += n; }
        if (n) say(L, `${F.last} lands ${n} knee${n === 1 ? "" : "s"} and elbows in close.`);
      } else if (a === 3) {
        if (A) s.ro += 1.2; else s.rp += 1.2;
        say(L, `${F.last} leans on the fence and banks control time.`);
      }
    }
    const order = rnd() < 0.5 ? [[0, pc, oc], [1, oc, pc]] : [[1, oc, pc], [0, pc, oc]];
    for (const [A, a, d] of order) {
      if (a !== 1) continue;
      const F = A ? O : P, D = A ? P : O;
      const trapSub = A === 1 && k.sub && trapNow(s, k);
      const p = clamp((0.25 + F.s.td15 / 6 - (D.s.tddef - 0.62) * 0.8 + (d === 0 ? 0.1 : 0)) * (A ? k.bv : 1) * (trapSub ? 1.4 : 1), 0.05, 0.85)
              * fat(A ? s.os : s.ps) * 0.6;
      if (rnd() < p) return tdLands(s, k, A, rnd, L);
      say(L, `${F.last} looks for the trip; ${D.last} balances.`);
    }
    if (pc === 2 || oc === 2) {
      if (rnd() < (pc === 3 || oc === 3 ? 0.5 : 0.75)) { s.pos = 0; head(L, "Back to the center"); say(L, "They break apart and reset in the center."); return; }
    }
    if ((pc === 3 || oc === 3) && rnd() < 0.25) { s.pos = 0; head(L, "The referee breaks them"); say(L, "Not much happening. The referee separates them."); return; }
    if (L && !L.headSet) head(L, "Grinding on the fence");
  }

  const SUBS = ["Rear Naked Choke", "Arm-Triangle Choke", "Guillotine Choke", "Kimura", "Armbar"];
  function ground(s, k, pc, oc, rnd, L) {
    const topIsP = s.pos === 2;
    const T = topIsP ? k.P : k.O, B = topIsP ? k.O : k.P;
    const tc = topIsP ? pc : oc, bc = topIsP ? oc : pc, tA = topIsP ? 0 : 1;
    const bHp = () => (topIsP ? s.oh : s.ph), bSt = topIsP ? s.os : s.ps, tSt = topIsP ? s.ps : s.os;
    const addPts = (A, v) => { if (A) s.ro += v; else s.rp += v; };
    const hitB = (v) => { if (topIsP) s.oh -= v; else s.ph -= v; };
    if (tc === 3) { s.pos = 0; head(L, `${T.last} lets ${B.last} up`); say(L, `${T.last} backs off and lets ${B.last} stand.`); return; }
    const ctrl = clamp(T.s.ctrl, 0.03, 0.5);
    addPts(tA, 1);
    if (tc === 0) {
      const n = poisson((2.5 + T.s.slpm * 0.7 + ctrl * 12) * 0.3 * fat(tSt) * (bc === 2 ? 0.5 : 1) * (tA ? k.bv : 1), rnd);
      hitB(n * 0.75 * T.pow * (tA ? k.bd : 1) * Math.sqrt(chin(B, bHp())));
      addPts(tA, n * 0.9);
      if (tA) s.so += n; else s.sp += n;
      say(L, `${T.last} postures up: ${n} shot${n === 1 ? "" : "s"} land from the top.`);
      if (bHp() < 22 && rnd() < (0.35 + (22 - bHp()) / 40) * 0.5) return finish(s, k, tA, "KO/TKO", "Ground and pound", rnd, L);
    } else if (tc === 1) {
      addPts(tA, 1);
      const trapSub = tA === 1 && k.sub && trapNow(s, k);
      let p = (0.03 + T.s.sub15 * 0.045 + (1 - bHp() / 100) * 0.1 + (1 - bSt / 100) * 0.08 + (bc === 0 ? 0.06 : 0)) * 0.45;
      p *= (tA ? k.bs : 1) * (trapSub ? 2.5 : 1);
      if (rnd() < clamp(p, 0.01, 0.35)) return finish(s, k, tA, "Submission", bc === 0 ? "Rear Naked Choke" : pickv(SUBS, rnd), rnd, L);
      say(L, `${T.last} hunts for ${pickv(["a choke", "an arm", "the back"], rnd)}; ${B.last} fights it off.`);
      if (rnd() < 0.25) { s.pos = 0; head(L, `${B.last} scrambles free`); say(L, `${B.last} scrambles free in the transition.`); return; }
    } else {
      addPts(tA, 0.5 + ctrl * 2);
      if (tA) s.os += 0.6; else s.ps += 0.6;
      say(L, `${T.last} keeps ${B.last} pinned.`);
    }
    if (bc === 0) {
      let p = (0.16 + (B.s.tddef - 0.62) * 0.5 + (bSt - tSt) * 0.002 - ctrl * 0.3) * ([1.1, 1.2, 0.6][tc] || 1);
      if (tA) p /= k.bs;
      if (rnd() < clamp(p, 0.04, 0.6)) { s.pos = 0; head(L, `${B.last} gets back up`, tA ? "good" : "bad"); say(L, `${B.last} wall-walks back to the feet.`); return; }
      say(L, `${B.last} tries to stand; ${T.last} keeps them down.`);
    } else if (bc === 1) {
      addPts(1 - tA, 0.5);
      const p = clamp((0.006 + B.s.sub15 * 0.012 + (1 - tSt / 100) * 0.015) * (tA ? 1 : k.bs), 0.003, 0.08);
      if (rnd() < p) return finish(s, k, 1 - tA, "Submission", pickv(["Triangle Choke", "Armbar", "Guillotine Choke"], rnd), rnd, L);
      say(L, `${B.last} attacks off the back; ${T.last} stays safe.`);
    }
    if (L && !L.headSet) head(L, topIsP ? `${k.P.last} in control on top` : `${k.O.last} in control on top`, topIsP ? "good" : "bad");
  }

  function pending(s, k, choice, rnd, L) {
    const P = k.P, O = k.O;
    if (L) L.pc = SETS[3 + s.pend][choice].id;
    if (s.pend === 1) {
      if (choice === 0) {
        const p = clamp(0.28 + (1 - s.oh / 100) * 0.55 + (P.pow - 1) * 0.15, 0.12, 0.8);
        s.ps -= 5; s.rp += 4;
        if (rnd() < p) { s.pend = 0; return finish(s, k, 0, "KO/TKO", s.how === "Head Kick" ? "Head Kick" : "Punches", rnd, L); }
        head(L, `${O.last} survives the storm`); say(L, `${O.last} survives the storm and ties up. ${P.last} burned gas.`);
        if (rnd() < 0.5) s.pos = 1;
      } else {
        s.rp += 3; head(L, `${P.last} banks the knockdown`, "good"); say(L, `${P.last} stays composed and lets ${O.last} back up. The damage is banked.`);
      }
    } else {
      let p = choice === 0 ? 0.5 + s.ph / 220 + s.ps / 450 : 0.32 + s.ph / 260;
      p -= (O.pow - 1) * 0.12 + (s.hist ? 0.2 : 0) + (k.bd - 1) * 0.1;
      if (rnd() > clamp(p, 0.08, 0.95)) { s.pend = 0; return finish(s, k, 1, "KO/TKO", s.how === "Head Kick" ? "Head Kick" : "Punches", rnd, L); }
      if (choice === 1 && rnd() < 0.22 * P.pow) {
        s.oh -= 12; s.rp += 6; head(L, `${P.last} fires back and stuns ${O.last}!`, "good");
        say(L, `${P.last.toUpperCase()} FIRES BACK off the canvas and stuns ${O.last}!`, "win");
      } else {
        head(L, `${P.last} survives`, "good");
        say(L, `${P.last} ${choice === 0 ? "covers up, grabs a leg and survives" : "swings wild and somehow survives"}.`);
        if (choice === 0 && rnd() < 0.4) { s.pos = 3; say(L, `${O.last} follows them to the mat.`); }
      }
    }
    s.pend = 0; s.hist = 0;
    tail(s, k, rnd, L, 15);
  }

  function finish(s, k, A, meth, det, rnd, L) {
    s.over = 1; s.win = A ? 0 : 1; s.meth = meth; s.det = det; s.er = s.r;
    s.et = Math.min(RS - 1, s.t + Math.floor(3 + rnd() * (DT - 4)));
    const F = A ? k.O : k.P;
    head(L, `${F.last} wins by ${meth}!`, A ? "bad" : "good");
    say(L, `${F.last.toUpperCase()} WINS by ${meth} (${det}), round ${s.r}, ${clock(s.et)}.`, A ? "loss" : "win");
  }

  function endRound(s, k, rnd, L) {
    const rp = s.rp, ro = s.ro, big = Math.abs(rp - ro) > 30;
    let cp = 0, co = 0;
    for (let j = 0; j < 3; j++) {
      const dp = rp - ro + (rnd() - 0.5) * 6;
      const sc = dp >= 0 ? [10, big ? 8 : 9] : [big ? 8 : 9, 10];
      s.c[2 * j] += sc[0]; s.c[2 * j + 1] += sc[1];
      if (j === 0) { cp = sc[0]; co = sc[1]; }
    }
    s.rounds.push({ r: s.r, cp, co, sp: s.sp, so: s.so, kp: s.kp, ko: s.ko, tp: s.tp, to: s.to });
    say(L, `End of round ${s.r}.`, "bell");
    s.rp = 0; s.ro = 0; s.sp = 0; s.so = 0; s.tp = 0; s.to = 0; s.kp = 0; s.ko = 0;
    if (s.r === k.n) return decision(s, k, L);
    s.r++; s.t = 0; s.pos = 0;
    const cap = 100 - 3 * (s.r - 1);
    s.ps = Math.min(cap, s.ps + 25); s.os = Math.min(cap, s.os + 25);
    s.ph = Math.min(100, s.ph + 7); s.oh = Math.min(100, s.oh + 7);
  }

  function decision(s, k, L) {
    let pw = 0, ow = 0;
    const cards = [];
    for (let j = 0; j < 3; j++) {
      const a = s.c[2 * j], b = s.c[2 * j + 1];
      cards.push(`${a}-${b}`);
      if (a > b) pw++; else if (b > a) ow++;
    }
    s.over = 1; s.er = k.n; s.et = RS; s.meth = "Decision"; s.cards = cards.join(", ");
    if (pw === ow) { s.win = 0.5; s.det = "Draw"; head(L, "It's a draw"); say(L, `DRAW (${s.cards}).`, "bell"); return; }
    const kind = pw === 3 || ow === 3 ? "Unanimous" : (pw + ow === 3 ? "Split" : "Majority");
    s.win = pw > ow ? 1 : 0; s.det = kind;
    const F = pw > ow ? k.P : k.O;
    head(L, `${F.last} wins on the cards`, pw > ow ? "good" : "bad");
    say(L, `${F.last.toUpperCase()} WINS by ${kind.toLowerCase()} decision (${s.cards}).`, pw > ow ? "win" : "loss");
  }

  // ---------- evaluation ----------
  function rollout(s, k, rnd) {
    let g = 0;
    while (!s.over && g++ < 500) step(s, k, sample(weights(s, k, 0), rnd), rnd, null);
    return s.win;
  }
  const optionCount = (s) => SETS[setFor(s, 0)].length;
  // Win chance of each call: take it now, then both corners call it the way
  // fighters with their habits usually do, to the end of the fight. Same
  // random seeds for every call, so the comparison is like for like.
  function evalOption(s, k, j, N, seed) {
    let tot = 0;
    for (let i = 0; i < N; i++) {
      const rnd = seeded(seed + i * 7919);
      const s2 = clone(s);
      step(s2, k, j, rnd, null);
      tot += s2.over ? s2.win : rollout(s2, k, rnd);
    }
    return tot / N;
  }
  function habits(s, k) {
    const n = weights(s, k, 0);
    let tot = 0; for (let i = 0; i < n; i++) tot += W[i];
    return Array.from({ length: n }, (_, i) => W[i] / tot);
  }
  function startChance(k, N, seed) {
    let tot = 0;
    for (let i = 0; i < N; i++) {
      const rnd = seeded(seed + i * 104729);
      tot += rollout(initState(k, rnd), k, rnd);
    }
    return tot / N;
  }
  // History pushes back: find the opponent boost at which a typical corner
  // starts this spot with a fair-but-hard win chance for the situation.
  function target(k) {
    const m = k.margin, left = k.n - k.r0 + 1;
    if (m < 0 && -m >= left) return 0.1; // the cards are gone: a finish or nothing
    return m <= -2 ? 0.2 : m === -1 ? 0.28 : m === 0 ? 0.38 : m === 1 ? 0.55 : 0.65;
  }
  function calibrate(k, N) {
    N = N || 300;
    const want = target(k), seed = hashStr(k.raw.id);
    let lo = 0.15, hi = 14;
    for (let i = 0; i < 10; i++) {
      const mid = Math.sqrt(lo * hi);
      setBoost(k, mid);
      if (startChance(k, N, seed) > want) lo = mid; else hi = mid;
    }
    setBoost(k, Math.sqrt(lo * hi));
    return k.boost;
  }

  // Score: the share of simulated corners who did worse with the same
  // spots. Each one calls it like a fighter with these habits, reading the
  // situation with its own skill -- as many worse than habit as better.
  function score(decisions, seed) {
    const mine = decisions.reduce((a, d) => a + (d.best - d.Q[d.pick]), 0);
    const rnd = seeded(seed), M = 2000;
    let worse = 0, ties = 0;
    for (let c = 0; c < M; c++) {
      const u1 = rnd() || 1e-9, u2 = rnd();
      const beta = Math.sqrt(-2 * Math.log(u1)) * Math.cos(2 * Math.PI * u2) * 1.2;
      let loss = 0;
      for (const d of decisions) {
        let tot = 0;
        const w = d.Q.map((q, j) => { const v = d.pi[j] * Math.exp(beta * q * 40); tot += v; return v; });
        let r = rnd() * tot, j = 0;
        for (; j < w.length - 1; j++) { r -= w[j]; if (r <= 0) break; }
        loss += d.best - d.Q[j];
      }
      if (loss > mine + 1e-9) worse++; else if (Math.abs(loss - mine) <= 1e-9) ties++;
    }
    return Math.round(100 * (worse + ties / 2) / M);
  }
  const gradeOf = (d) => { const g = (d.best - d.Q[d.pick]) * 100; return g <= 1.5 ? "G" : g <= 3.5 ? "Y" : g <= 7 ? "O" : "R"; };

  function lookText(s, k) {
    if (s.pend === 2) return { t: `${k.O.last} is swarming`, d: "you're hurt and on the canvas", hot: true };
    if (s.pend === 1) return { t: `${k.O.last} is hurt`, d: "on the canvas, covering up", hot: false };
    const set = setFor(s, 1);
    const hot = trapNow(s, k) && set === 0 && s.look === k.hTac;
    if (hot) { const h = HIST_LOOK[k.histKey]; return { t: h[0], d: h[1], hot: true }; }
    const l = LOOKS[set][s.look];
    return { t: l[0], d: l[1], hot: false };
  }

  window.RH = { SETS, prepSpot, initState, step, clone, evalOption, habits, calibrate, startChance, score, gradeOf,
                setFor, optionCount, lookText, trapNow, rollout, seeded, hashStr, clock, weights, sample, setBoost, target };
})();

/* ---------------- UI ---------------- */
(function () {
  "use strict";
  if (typeof document === "undefined" || !document.getElementById("rh-app")) return;
  const RH = window.RH, META = window.GAMES_DATA;
  const app = document.getElementById("rh-app");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const clock = RH.clock, RS = 300;
  const N_EVAL = 1200;
  const SQ = { G: "🟩", Y: "🟨", O: "🟧", R: "🟥" };
  const GMARK = { G: "✓", Y: "≈", O: "!", R: "✗" };
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const pct = (x) => `${Math.round(x * 100)}%`;
  const fmtDate = (d) => `${MONTHS[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}`;
  const KEY = "rh2";
  const load = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { return {}; } };
  const save = (fn) => { try { const d = load(); fn(d); localStorage.setItem(KEY, JSON.stringify(d)); } catch (e) { /* storage blocked */ } };

  let SPOTS = null;
  const BY_ID = {};
  let G = null; // the fight in progress

  // ---------- daily ----------
  const dayMs = 86400000;
  const localMidnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const startMs = (() => { const [y, m, d] = META.dailyStart.split("-").map(Number); return new Date(y, m - 1, d).getTime(); })();
  const todayNo = () => Math.round((localMidnight(new Date()) - startMs) / dayMs) + 1;
  function dailySpot(no) {
    for (let i = no - 1; i >= 0; i--) { const s = BY_ID[META.schedule[i % META.schedule.length]]; if (s) return s; }
    return SPOTS[0];
  }
  function streak(days) {
    let n = 0, no = todayNo();
    if (!days[no]) no--;
    while (days[no]) { n++; no--; }
    return n;
  }

  // ---------- describing a spot ----------
  const histLine = (raw) => {
    const h = raw.h, o = raw.o.n;
    if (/Decision/.test(h.m)) return `${o} by ${h.m.replace("Decision - ", "").toLowerCase()} decision`;
    return `${o} by ${h.m}${h.dt ? ", " + h.dt.replace(/ At Distance| On Ground| In Clinch/i, "").toLowerCase() : ""}, R${h.r} ${h.t}`;
  };
  function situation(k) {
    const r = k.r0, n = k.n;
    const rw = k.prior.filter((x) => x.cp > x.co).length, rl = k.prior.filter((x) => x.co > x.cp).length;
    let big;
    const sub = r === 1 ? `Round 1 of ${n}` : `on the cards (est.) · Round ${r} of ${n}`;
    if (r === 1) big = "The opening bell";
    else if (k.margin < 0) big = `Down ${rw}–${rl}`;
    else if (k.margin > 0) big = `Up ${rw}–${rl}`;
    else big = `All square, ${rw}–${rl}`;
    const kind = r === 1 ? "From the first bell" : k.margin < 0 ? (r === n ? "Need a finish" : "Comeback") : k.margin > 0 ? "Protect the lead" : "Swing round";
    return { big, sub, kind };
  }
  const autoStory = (k) => {
    const h = k.raw.h, P = k.P.last, O = k.O.last;
    if (/Decision/.test(h.m)) return `${O} won this one on the cards. You start round ${k.n}: ${k.margin < 0 ? "behind, so the last five minutes are all you have" : "close enough that one big round could flip it"}.`;
    return `${P} was stopped in round ${h.r} at ${h.t}. You start at the bell of that round${k.r0 > 1 ? `, with round${k.r0 > 2 ? "s 1–" + (k.r0 - 1) : " 1"} already scored` : ""}.`;
  };

  // ---------- screens ----------
  function home() {
    if (G) G.token.dead = true;
    G = null;
    const st = load(), days = st.days || {}, no = todayNo(), raw = dailySpot(no), k = RH.prepSpot(raw), sit = situation(k);
    const done = days[no];
    const week = [];
    const dow = (new Date().getDay() + 6) % 7;
    for (let i = 0; i < 7; i++) {
      const dno = no - dow + i, d = days[dno];
      week.push(`<div class="rh-wk${dno === no ? " is-today" : ""}"><span>${"MTWTFSS"[i]}</span><b>${d ? d.score : dno > no ? "" : "·"}</b></div>`);
    }
    const plays = Object.keys(days).length;
    app.innerHTML = `
      <section class="rh-today">
        <div class="rh-eyebrow">Today's fight · No. ${no}</div>
        <div class="rh-kind">${esc(sit.kind)}</div>
        <div class="rh-big display">${esc(sit.big)}</div>
        <div class="rh-sub">${esc(sit.sub)}</div>
        <p class="rh-you-are">You're <b class="rh-you">${esc(k.P.name)}</b> against <b class="rh-them">${esc(k.O.name)}</b> · ${esc(raw.ev)} · ${fmtDate(raw.d)}</p>
        ${done ? `<div class="rh-done">Today: <b>${done.score}</b> · ${done.win ? "history rewritten" : "history repeated"}<div class="rh-grid-sm">${done.grid.split("").map((g) => SQ[g]).join("")}</div></div>
          <div class="rh-row"><button class="rh-go" data-act="share-today">Share</button><button class="rh-ghost" data-act="replay">Play it again</button></div>`
          : `<button class="rh-go rh-wide" data-act="daily">Play today's fight</button>`}
        <p class="rh-note">Can you do better than ${esc(k.P.last)} did? A new fight every day.</p>
      </section>
      <h3 class="rh-h">More ways to play</h3>
      <div class="rh-modes">
        <button class="rh-mode" data-act="survivor"><b>Survivor</b><span>Title fights back to back. One loss ends it.${st.survBest ? ` Best run: ${st.survBest}` : ""}</span></button>
        <button class="rh-mode" data-act="classics"><b>Classics</b><span>${META.classics.length} famous upsets, any time</span></button>
        <button class="rh-mode" data-act="practice"><b>Practice</b><span>A random spot from ${META.count} five-round fights</span></button>
      </div>
      <h3 class="rh-h">Your week</h3>
      <div class="rh-week">${week.join("")}</div>
      <p class="rh-statline mono">${plays} played · streak ${streak(days)}${plays ? ` · average ${Math.round(Object.values(days).reduce((a, d) => a + d.score, 0) / plays)}` : ""}</p>
      <div class="rh-row"><button class="rh-link" data-act="how">How to play</button></div>`;
  }

  function classics() {
    const st = load(), best = st.best || {};
    app.innerHTML = `
      <button class="rh-back" data-act="home">&larr; Back</button>
      <h3 class="rh-h">Classics</h3>
      <div class="rh-list">${META.classics.map((id) => {
        const raw = BY_ID[id]; if (!raw) return "";
        const b = best[id];
        return `<button class="rh-item${b && b.win ? " is-won" : ""}" data-act="spot" data-id="${id}">
          <span class="rh-item-top mono">${esc(raw.ev)} · ${raw.d.slice(0, 4)}${b ? `<span>${b.win ? "Rewritten" : "Best"} ${b.score}</span>` : ""}</span>
          <span class="rh-item-names display">${esc(raw.p.n)} <em>vs</em> ${esc(raw.o.n)}</span>
          <span class="rh-item-hist">History: ${esc(histLine(raw))}</span></button>`;
      }).join("")}</div>`;
  }

  function howTo() {
    if (document.querySelector(".rh-modal")) return;
    const d = document.createElement("div");
    d.className = "rh-modal";
    d.innerHTML = `<div class="rh-modal-box" role="dialog" aria-label="How to play">
      <button class="rh-x" aria-label="Close">&times;</button>
      <h3 class="display">How to play</h3>
      <ul>
        <li>Each fight is a real moment from a real UFC title fight or main event. You're in the corner that lost.</li>
        <li>You start at the bell of the round where it turned, with the earlier rounds already on the cards.</li>
        <li>Every 30 seconds, read their look and make the call. Counters beat pressure, kicks beat waiting, a level change beats a big swing.</li>
        <li>Both fighters fight with the numbers they really had going into that night.</li>
        <li>On a keyboard, the number keys make the calls.</li>
      </ul>
      <p>After each exchange, the big number is how it moved your win chance. The square grades your call, whatever happened:</p>
      <div class="rh-key"><span class="rh-sq g-G">✓</span> best, or as good <span class="rh-sq g-Y">≈</span> close <span class="rh-sq g-O">!</span> costly <span class="rh-sq g-R">✗</span> a big miss</div>
      <p class="rh-fine">The grade comes from playing the rest of the fight out hundreds of times for every call you had. Your score is the share of simulated corners whose calls were worse than yours on the same spots, so a good call that didn't work still counts. The fights are simulated from real stats; the round-by-round cards before your round are our estimate.</p>
    </div>`;
    const close = () => { d.remove(); document.removeEventListener("keydown", onKey); };
    const onKey = (e) => { if (e.key === "Escape") close(); };
    d.addEventListener("click", (e) => { if (e.target === d || e.target.classList.contains("rh-x")) close(); });
    document.addEventListener("keydown", onKey);
    document.body.appendChild(d);
  }

  // ---------- the fight ----------
  const tick = () => new Promise((r) => setTimeout(r, 0));
  async function startSpot(raw, mode, extra) {
    if (G) G.token.dead = true;
    app.innerHTML = `<div class="rh-loading"><span class="rh-spin"></span> Setting up ${esc(raw.p.n)} vs ${esc(raw.o.n)}…</div>`;
    await tick(); await tick();
    const k = RH.prepSpot(raw);
    RH.calibrate(k);
    const rnd = RH.seeded((Math.random() * 4294967296) >>> 0);
    const s = RH.initState(k, rnd);
    G = { raw, k, s, rnd, mode, extra: extra || {}, decisions: [], feed: [], wc: [], token: {}, busy: false, last: null, between: false };
    G.ev = evaluate(s, k, G.token);
    intro();
    window.scrollTo(0, 0);
  }

  async function evaluate(s, k, token) {
    const n = RH.optionCount(s), Q = [], seed = (Math.random() * 1e9) >>> 0;
    for (let j = 0; j < n; j++) {
      Q.push(RH.evalOption(s, k, j, N_EVAL, seed));
      await tick();
      if (token.dead) return null;
    }
    const pi = RH.habits(s, k);
    const V = Q.reduce((a, q, j) => a + q * pi[j], 0);
    return { Q, pi, V, best: Math.max(...Q) };
  }

  function tape(k) {
    const p = k.P, o = k.O, ps = p.s, os = o.s;
    const ht = (i) => (i ? `${Math.floor(i / 12)}'${Math.round(i % 12)}"` : "--");
    const row = (label, a, b, fmt, hi) => {
      const better = a == null || b == null || hi == null ? 0 : (hi ? a - b : b - a);
      return `<tr><td class="${better > 0 ? "rh-up" : ""}">${a == null ? "--" : fmt(a)}</td><th>${label}</th><td class="${better < 0 ? "rh-up" : ""}">${b == null ? "--" : fmt(b)}</td></tr>`;
    };
    const f1 = (x) => x.toFixed(1), pc = (x) => Math.round(x * 100) + "%";
    return `<table class="rh-tape mono"><thead><tr><td class="rh-you">${esc(p.last)}</td><th>Walking in</th><td class="rh-them">${esc(o.last)}</td></tr></thead>
      ${row("UFC record", p.w + p.l ? `${p.w}-${p.l}` : "debut", o.w + o.l ? `${o.w}-${o.l}` : "debut", (x) => x, null)}
      ${row("Age", p.age, o.age, (x) => x, null)}
      ${row("Height", p.h, o.h, ht, true)}
      ${row("Reach", p.rc, o.rc, (x) => x + '"', true)}
      ${row("Strikes / min", ps.slpm, os.slpm, f1, true)}
      ${row("Absorbed / min", ps.sapm, os.sapm, f1, false)}
      ${row("Strike defense", ps.def, os.def, pc, true)}
      ${row("Takedowns / 15", ps.td15, os.td15, f1, true)}
      ${row("Takedown defense", ps.tddef, os.tddef, pc, true)}
      ${row("Subs / 15", ps.sub15, os.sub15, f1, true)}</table>`;
  }

  const modeTag = () => G.mode === "daily" ? `Today's fight · No. ${G.extra.no}${G.extra.replay ? " · replay" : ""}` : G.mode === "survivor" ? `Survivor · fight ${G.extra.run + 1}` : G.mode === "classic" ? "Classic" : "Practice";

  async function intro() {
    const { raw, k } = G, sit = situation(k);
    app.innerHTML = `
      <button class="rh-back" data-act="home">&larr; Back</button>
      <section class="rh-intro">
        <div class="rh-eyebrow">${esc(modeTag())}</div>
        <div class="rh-kind">${esc(sit.kind)}</div>
        <div class="rh-big display">${esc(sit.big)}</div>
        <div class="rh-sub">${esc(sit.sub)}</div>
        <p class="rh-you-are">You're <b class="rh-you">${esc(k.P.name)}</b> against <b class="rh-them">${esc(k.O.name)}</b><br><span class="mono">${esc(raw.evf)} · ${esc(raw.wc)} · ${fmtDate(raw.d)}</span></p>
        ${k.prior.length ? `<div class="rh-prior">${k.prior.map((r) => `<span class="${r.cp > r.co ? "is-won" : "is-lost"}">R${r.r} ${r.cp}-${r.co}<small>sig ${r.sp}–${r.so}</small></span>`).join("")}</div>` : ""}
        <p class="rh-story">${esc(raw.st || autoStory(k))}</p>
        <div class="rh-hist"><span class="rh-label">What really happened</span>${esc(histLine(raw))}</div>
        <div class="rh-wc0">Win chance now <b id="rh-wc0">…</b></div>
        <button class="rh-go rh-wide" data-act="begin">Take the corner</button>
        <details class="rh-tape-wrap"><summary>Tale of the tape</summary>${tape(k)}</details>
      </section>`;
    const ev = await G.ev;
    const el = document.getElementById("rh-wc0");
    if (ev && el) el.textContent = pct(ev.V);
  }

  function octagon(s, k) {
    // Fighter positions on a top-down mat: where they stand says what's happening.
    const look = s.look;
    let p = [110, 112], o = [190, 92], cap = "Standing";
    if (s.pend === 2) { p = [150, 112]; o = [164, 92]; cap = "You're down"; }
    else if (s.pend === 1) { p = [138, 100]; o = [160, 116]; cap = `${k.O.last} is down`; }
    else if (s.pos === 1) { p = [222, 64]; o = [240, 78]; cap = "Clinch · on the fence"; }
    else if (s.pos === 2) { p = [150, 96]; o = [150, 110]; cap = "You're on top"; }
    else if (s.pos === 3) { p = [150, 110]; o = [150, 96]; cap = "You're on your back"; }
    else if ([0, 3, 4, 5].includes(look)) { p = [96, 122]; o = [150, 102]; }
    else if (look === 6) { p = [118, 108]; o = [214, 68]; }
    const ini = (n) => n.replace(/[^A-Za-z]/g, "").slice(0, 3).toUpperCase();
    const flat = (who) => (s.pos === 2 && who === "o") || (s.pos === 3 && who === "p") || (s.pend === 2 && who === "p") || (s.pend === 1 && who === "o");
    const tok = (xy, who, name) => `<g class="rh-tok rh-tok-${who}${flat(who) ? " is-flat" : ""}" style="transform:translate(${xy[0]}px,${xy[1]}px)"><circle r="15"></circle><text y="4">${esc(ini(name))}</text></g>`;
    const order = s.pos === 3 || s.pend === 2 ? [tok(p, "p", k.P.last), tok(o, "o", k.O.last)] : [tok(o, "o", k.O.last), tok(p, "p", k.P.last)];
    return `<svg class="rh-oct" viewBox="0 0 300 200" role="img" aria-label="${esc(cap)}">
      <polygon points="96,6 204,6 282,56 282,144 204,194 96,194 18,144 18,56" class="rh-oct-fence"></polygon>
      <polygon points="100,14 200,14 272,61 272,139 200,186 100,186 28,139 28,61" class="rh-oct-mat"></polygon>
      <text x="150" y="106" class="rh-oct-logo">CALL THE CARD</text>
      ${order.join("")}
      <text x="150" y="180" class="rh-oct-cap">${esc(cap.toUpperCase())}</text></svg>`;
  }

  function scoreboard(s, k) {
    const all = [...k.prior, ...s.rounds];
    const won = (side) => all.filter((r) => (side ? r.co > r.cp : r.cp > r.co)).length;
    const bar = (v, cls) => `<div class="rh-bar ${cls}"><span style="width:${Math.max(0, Math.min(100, v))}%"></span></div>`;
    const dots = (n, side) => Array.from({ length: k.n }, (_, i) => `<i class="${i < n ? "on-" + side : ""}"></i>`).join("");
    const t = s.over ? clock(s.et) : clock(RS - s.t);
    return `<div class="rh-sb">
      <div class="rh-sb-side"><div class="rh-sb-name"><span class="rh-you">${esc(k.P.last)}</span> <em>you</em></div><div class="rh-dots">${dots(won(0), "p")}</div>${bar(s.ph, "hp")}${bar(s.ps, "gas")}</div>
      <div class="rh-sb-mid"><div class="rh-sb-rd mono">R${s.over ? s.er : s.r}</div><div class="rh-sb-clock display">${t}</div></div>
      <div class="rh-sb-side rh-right"><div class="rh-sb-name"><span class="rh-them">${esc(k.O.last)}</span></div><div class="rh-dots">${dots(won(1), "o")}</div>${bar(s.oh, "hp")}${bar(s.os, "gas")}</div>
    </div>
    <div class="rh-legend mono"><span>rounds (est.)</span><span>health</span><span>gas</span></div>`;
  }

  function resultCard(r) {
    if (!r) return "";
    const d = Math.round((r.after - r.before) * 100);
    const g = r.grade;
    const gtxt = !g ? "" : g === "G" ? (r.isBest ? "the best one." : "as good as the best.") : `${{ Y: "close.", O: "costly.", R: "a big miss." }[g]} Best was ${esc(r.bestName)} (${pct(r.bestQ)} vs ${pct(r.myQ)}).`;
    return `<div class="rh-res">
      <div class="rh-res-top"><span class="rh-delta ${d > 0 ? "up" : d < 0 ? "down" : ""}">${d > 0 ? "+" : ""}${d}</span>
        <div><div class="rh-res-head rh-tone-${r.tone || "flat"}">${esc(r.head || "The exchange")}</div>
        <div class="rh-res-lines">${r.lines.map((l) => `<div class="${l.cls}">${esc(l.text)}</div>`).join("")}</div>
        <div class="rh-res-wc mono">Win chance ${pct(r.before)} → ${pct(r.after)}</div></div></div>
      ${g ? `<div class="rh-res-grade"><span class="rh-sq g-${g}">${GMARK[g]}</span><span>Your call, ${esc(r.myName)}: ${gtxt}</span></div>` : ""}
    </div>`;
  }

  function pbp(list) {
    return `<details class="rh-pbp"><summary>Play-by-play</summary>${list.map((f) => `
      <div class="rh-pbp-item"><span class="mono">R${f.r} ${f.t}</span> ${f.grade ? `<span class="rh-sq sm g-${f.grade}">${GMARK[f.grade]}</span>` : ""} <b>${esc(f.call)}</b>${f.look ? ` <span class="rh-dim">vs ${esc(f.look.toLowerCase())}</span>` : ""}. ${f.lines.map((l) => esc(l.text)).join(" ")}</div>`).join("") || "<div class='rh-pbp-item'>Nothing yet.</div>"}</details>`;
  }

  function fightScreen() {
    const { s, k } = G;
    const set = RH.setFor(s, 0), opts = RH.SETS[set], look = RH.lookText(s, k);
    let body;
    if (G.between) {
      const r = s.rounds[s.rounds.length - 1];
      body = `<div class="rh-between">
          ${resultCard(G.last)}
          <div class="rh-eyebrow">End of round ${r.r}</div>
          <div class="rh-big display">${r.cp > r.co ? `${esc(k.P.last)} takes it` : `${esc(k.O.last)} takes it`}</div>
          <div class="rh-sub mono">Judges so far: ${[0, 1, 2].map((j) => `${s.c[2 * j]}-${s.c[2 * j + 1]}`).join(" · ")}</div>
          <div class="rh-row"><button class="rh-go" data-act="next-round">Start round ${s.r}</button>${r.r >= k.hr ? `<button class="rh-ghost" data-act="sim-rest">Let it play out</button>` : ""}</div>
        </div>`;
    } else {
      body = `<div class="rh-look${look.hot ? " is-hot" : ""}"><span class="rh-label">Their look</span><b>${esc(look.t)}</b><span>${esc(look.d)}</span></div>
        <div class="rh-callhead"><span class="rh-label">Your call</span><span class="mono">R${s.r} · ${clock(RS - s.t)} left</span></div>
        <div class="rh-opts">${opts.map((o, i) => `
          <button class="rh-opt" data-act="call" data-i="${i}" ${G.busy ? "disabled" : ""}><span class="rh-opt-k mono">${i + 1}</span><span class="rh-opt-name">${esc(o.name)}</span><span class="rh-opt-desc">${esc(o.desc)}</span></button>`).join("")}
        </div>
`;
    }
    const top = G.between ? "" : G.busy ? `<div class="rh-snap"><span class="rh-spin"></span> ${esc(G.busyText || "Reading the fight…")}</div>` : resultCard(G.last);
    app.innerHTML = `
      ${scoreboard(s, k)}
      <div class="rh-stage">${octagon(s, k)}</div>
      ${top}
      ${body}
      ${pbp(G.feed.slice().reverse())}
      <div class="rh-row rh-foot"><button class="rh-link" data-act="restart">↺ Start over</button><button class="rh-link" data-act="how">How to play</button></div>`;
  }

  async function call(i) {
    if (!G || G.busy || G.s.over || G.between) return;
    const g = G, { s, k } = g;
    const set = RH.setFor(s, 0);
    g.busy = true; g.busyText = "Grading your call…"; fightScreen();
    const ev = await g.ev;
    if (!ev || G !== g) return;
    const r0 = s.r, t0 = s.t, lookAtCall = RH.lookText(s, k).t;
    const L = { lines: [], head: "", tone: "" };
    RH.step(s, k, i, g.rnd, L);
    const d = { Q: ev.Q, pi: ev.pi, best: ev.best, pick: i, set, r: r0 };
    d.grade = RH.gradeOf(d);
    g.decisions.push(d);
    const bj = ev.Q.indexOf(ev.best);
    const res = { head: L.head, tone: L.tone, lines: L.lines, before: ev.V, grade: d.grade, isBest: bj === i,
                  bestName: RH.SETS[set][bj].name, bestQ: ev.best, myQ: ev.Q[i], myName: RH.SETS[set][i].name };
    g.feed.push({ r: r0, t: clock(RS - t0), call: RH.SETS[set][i].name, look: lookAtCall, lines: L.lines, grade: d.grade });
    g.wc.push(ev.V);
    g.busyText = "The exchange plays out…"; fightScreen();
    g.token.dead = true; g.token = {};
    if (s.over) res.after = s.win;
    else {
      g.ev = evaluate(s, k, g.token);
      const e2 = await g.ev;
      if (!e2 || G !== g) return;
      res.after = e2.V;
    }
    g.last = res; g.busy = false;
    if (s.over) return end();
    g.between = s.r !== r0;
    fightScreen();
  }

  function simRest() {
    const { s, k } = G;
    G.token.dead = true;
    let guard = 0;
    while (!s.over && guard++ < 500) {
      const L = { lines: [], head: "" };
      const r0 = s.r, t0 = s.t, set = RH.setFor(s, 0);
      const pc = RH.sample(RH.weights(s, k, 0), G.rnd);
      RH.step(s, k, pc, G.rnd, L);
      G.feed.push({ r: r0, t: clock(RS - t0), call: RH.SETS[set][pc].name + " (auto)", look: "", lines: L.lines, grade: null });
    }
    G.simmed = true;
    end();
  }

  function end() {
    const { s, k, raw } = G;
    const won = s.win === 1, draw = s.win === 0.5;
    const sc = G.decisions.length ? RH.score(G.decisions, RH.hashStr(raw.id)) : 0;
    const grid = G.decisions.map((d) => d.grade).join("");
    G.wc.push(s.win);
    const mode = G.mode;
    save((st) => {
      st.best = st.best || {};
      const b = st.best[raw.id];
      if (!b || (won && !b.win) || (won === !!b.win && sc > b.score)) st.best[raw.id] = { score: sc, win: won };
      if (mode === "daily" && !G.extra.replay) { st.days = st.days || {}; if (!st.days[G.extra.no]) st.days[G.extra.no] = { id: raw.id, score: sc, grid, win: won }; }
      if (mode === "survivor") { const run = G.extra.run + (won ? 1 : 0); if (!st.survBest || run > st.survBest) st.survBest = run; }
    });
    const you = s.meth === "Decision" ? (draw ? `Draw (${s.cards})` : `${won ? k.P.name : k.O.name} by ${s.det.toLowerCase()} decision (${s.cards})`)
      : `${won ? k.P.name : k.O.name} by ${s.meth} (${s.det.toLowerCase()}), R${s.er} ${clock(s.et)}`;
    const verdict = won ? "History rewritten" : draw ? "A draw. History bent" : "History repeats";
    const rounds = [...k.prior, ...s.rounds];
    if (s.meth !== "Decision") rounds.push({ r: s.er, sp: s.sp, so: s.so, kp: s.kp, ko: s.ko, tp: s.tp, to: s.to, end: clock(s.et) });
    const realEnd = /Decision/.test(raw.h.m) ? null : raw.h.r;
    const realRow = (i) => raw.rr[i] ? `${raw.rr[i][0]}–${raw.rr[i][5]}${i + 1 === realEnd ? ` · ended ${raw.h.t}` : ""}` : "didn't happen";
    const rowsByRound = [];
    let cur = null;
    G.decisions.forEach((d) => { if (d.r !== cur) { rowsByRound.push(""); cur = d.r; } rowsByRound[rowsByRound.length - 1] += SQ[d.grade]; });
    const share = [`Rewrite History${mode === "daily" ? " No. " + G.extra.no : ""} 🥊`, `${k.P.last} vs ${k.O.last} · ${raw.ev} ${raw.d.slice(0, 4)}`,
      ...rowsByRound, `Score ${sc} · ${won ? "History rewritten ✅" : draw ? "Draw" : "History repeats ❌"}`, "callthecard.com/games/rewrite-history/"].join("\n");
    G.share = share;
    const counts = { G: 0, Y: 0, O: 0, R: 0 }; for (const g of grid) counts[g]++;
    const chart = (() => {
      const v = G.wc, w = 300, h = 80; if (v.length < 2) return "";
      const pts = v.map((x, i) => `${(i / (v.length - 1) * w).toFixed(1)},${(4 + (1 - x) * (h - 8)).toFixed(1)}`).join(" ");
      return `<svg class="rh-chart" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="Win chance after each call">
        <line x1="0" x2="${w}" y1="${h / 2}" y2="${h / 2}" class="mid"></line><polyline points="${pts}" vector-effect="non-scaling-stroke"></polyline></svg>
        <div class="rh-chart-ax mono"><span>start ${pct(v[0])}</span><span>50%</span><span>end ${pct(v[v.length - 1])}</span></div>`;
    })();
    const left = localMidnight(new Date()) + dayMs - Date.now();
    app.innerHTML = `
      <section class="rh-end ${won ? "is-won" : draw ? "is-draw" : "is-lost"}">
        <div class="rh-eyebrow">${esc(modeTag())}</div>
        <div class="rh-verdict display">${verdict}</div>
        <div class="rh-you-res">${esc(you)}</div>
        <div class="rh-hist"><span class="rh-label">What really happened</span>${esc(histLine(raw))}</div>
        ${G.decisions.length ? `<div class="rh-score"><b class="display">${sc}</b><span>Your calls beat ${sc}% of simulated corners on the same spots</span></div>
        <div class="rh-grid-lg">${rowsByRound.map((r) => `<div>${r}</div>`).join("")}</div>
        <div class="rh-counts mono">✓ ${counts.G} · ≈ ${counts.Y} · ! ${counts.O} · ✗ ${counts.R}${G.simmed ? " · rest played out" : ""}</div>` : ""}
        <div class="rh-row">
          <button class="rh-go" data-act="share">Share</button>
          ${mode === "survivor" && won ? `<button class="rh-go" data-act="survivor-next">Next fight</button>` : ""}
          ${mode === "survivor" && !won ? `<button class="rh-ghost" data-act="survivor">New run</button>` : ""}
          <button class="rh-ghost" data-act="home">Home</button>
        </div>
        ${mode === "survivor" ? `<p class="rh-note">${won ? `Run: ${G.extra.run + 1} straight.` : `Run over after ${G.extra.run} win${G.extra.run === 1 ? "" : "s"}.`}</p>` : ""}
        ${mode === "daily" ? `<p class="rh-note">Next fight in ${Math.floor(left / 3600000)}h ${Math.floor(left / 60000) % 60}m</p>` : ""}
        <h3 class="rh-h">Win chance, call by call</h3>${chart}
        <details class="rh-tape-wrap" open><summary>Your fight vs the real one</summary>
          <table class="rh-real mono"><tr><th>Round</th><th>Yours (sig. strikes)</th><th>Real</th></tr>
          ${rounds.map((r, i) => `<tr><td>R${r.r}</td><td>${r.real ? "<i>as it was</i>" : `${r.sp}–${r.so}${r.kp || r.ko ? ` · KD ${r.kp}–${r.ko}` : ""}${r.tp || r.to ? ` · TD ${r.tp}–${r.to}` : ""}${r.end ? ` · ended ${r.end}` : ""}`}</td><td>${realRow(i)}</td></tr>`).join("")}
          </table></details>
        ${pbp(G.feed)}
      </section>`;
    window.scrollTo(0, 0);
  }

  async function doShare(text) {
    try {
      if (navigator.share && /Mobi|Android|iPhone/i.test(navigator.userAgent)) { await navigator.share({ text }); return; }
      await navigator.clipboard.writeText(text);
      toast("Copied. Paste it anywhere.");
    } catch (e) { toast("Couldn't copy"); }
  }
  function toast(msg) {
    const t = document.createElement("div"); t.className = "rh-toast"; t.textContent = msg;
    document.body.appendChild(t); setTimeout(() => t.remove(), 2200);
  }

  function randomSpot(exclude, titleOnly) {
    const pool = SPOTS.filter((s) => !exclude.has(s.id) && (!titleOnly || /Title/.test(s.wc)));
    return pool[Math.floor(Math.random() * pool.length)];
  }

  // ---------- events ----------
  app.addEventListener("click", (e) => {
    const b = e.target.closest("[data-act]"); if (!b) return;
    const act = b.dataset.act, no = todayNo();
    if (act === "home") return home();
    if (act === "how") return howTo();
    if (act === "daily") return startSpot(dailySpot(no), "daily", { no });
    if (act === "replay") return startSpot(dailySpot(no), "daily", { no, replay: true });
    if (act === "share-today") {
      const d = (load().days || {})[no], raw = dailySpot(no);
      return doShare([`Rewrite History No. ${no} 🥊`, `${raw.p.n.split(" ").pop()} vs ${raw.o.n.split(" ").pop()} · ${raw.ev} ${raw.d.slice(0, 4)}`,
        d.grid.split("").map((g) => SQ[g]).join(""), `Score ${d.score} · ${d.win ? "History rewritten ✅" : "History repeats ❌"}`, "callthecard.com/games/rewrite-history/"].join("\n"));
    }
    if (act === "classics") return classics();
    if (act === "spot") return startSpot(BY_ID[b.dataset.id], "classic");
    if (act === "practice") return startSpot(randomSpot(new Set([META.schedule[no - 1]])), "practice");
    if (act === "survivor") return startSpot(randomSpot(new Set(), true), "survivor", { run: 0, seen: [] });
    if (act === "survivor-next") {
      const seen = new Set([...(G.extra.seen || []), G.raw.id]);
      return startSpot(randomSpot(seen, true), "survivor", { run: G.extra.run + 1, seen: [...seen] });
    }
    if (act === "begin") { fightScreen(); return app.scrollIntoView({ block: "start" }); }
    if (act === "call") return call(+b.dataset.i);
    if (act === "next-round") { G.between = false; G.last = null; return fightScreen(); }
    if (act === "sim-rest") return simRest();
    if (act === "restart") { if (G) return startSpot(G.raw, G.mode, G.extra); return; }
    if (act === "share") return doShare(G.share);
  });
  document.addEventListener("keydown", (e) => {
    if (!G || G.busy || e.metaKey || e.ctrlKey || e.altKey || document.querySelector(".rh-modal")) return;
    if (G.between && e.key === "Enter") { G.between = false; G.last = null; return fightScreen(); }
    const n = +e.key;
    if (n >= 1 && n <= 9 && !G.between && !G.s.over && document.querySelector(".rh-opts")) {
      if (n <= RH.optionCount(G.s)) { e.preventDefault(); call(n - 1); }
    }
  });

  app.innerHTML = `<div class="rh-loading"><span class="rh-spin"></span> Loading fights…</div>`;
  fetch("spots.json").then((r) => r.json()).then((d) => {
    SPOTS = d.spots; SPOTS.forEach((s) => (BY_ID[s.id] = s));
    home();
  }).catch(() => { app.innerHTML = `<p class="rh-note">Couldn't load the fights. Refresh to try again.</p>`; });
})();
