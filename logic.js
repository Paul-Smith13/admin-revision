/* The "brains" of the web app: no screens in here, so it can be tested on its own.

   This is the desktop app's engine (engine/*.py) rewritten in JavaScript,
   because iPhones and iPads can't run Python. It works the same way:

   - Progress:   his answers, Leitner boxes 1-5, strong/weak topics, streak
   - choose():   which questions to ask (missed first, then new, then due)
   - Session:    one practice session; wrong answers come back 3 questions later
   - marking:    command-word tips and pre-ticked marking points for exam answers
   - revision:   sorts flashcards into topic groups for the "Revise key terms" page
   - SortRound:  the command word sorting game
   - mergeProgress(): joins two copies of his progress (e.g. iPhone + iPad)

   The tests are in tests/logic.test.js. Run them with "Run Tests.bat".
*/
(function (root) {
  "use strict";

  // ---------- settings (the same numbers as engine/config.py) ----------

  // A card moves up a box when he gets it right and drops to box 1 when wrong.
  // This is how many days to wait before asking it again in each box.
  const BOX_WAIT_DAYS = { 1: 0, 2: 1, 3: 2, 4: 4, 5: 7 };
  const MASTERED_BOX = 4;       // box 4 or 5 counts as "learned"
  const RECENT_ANSWERS = 30;    // last 30 answers per topic decide strong/weak
  const MAX_SIZE = 200;         // most questions in one session
  const RETRY_GAP = 3;          // a wrong answer comes back this many questions later
  const SORT_ROUND_SIZE = 10;   // statements in one round of the sorting game
  const SESSIONS_KEPT = 100;    // how many finished sessions the log keeps
  const SAVE_VERSION = 1;

  // ---------- dates ----------
  // Dates are kept as "2027-04-27" text, in his own time zone (never UTC),
  // so "today" changes at his midnight, not at midnight in London.

  function dayString(date) {
    const y = date.getFullYear();
    const m = String(date.getMonth() + 1).padStart(2, "0");
    const d = String(date.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }

  function parseDay(text) {
    const [y, m, d] = text.split("-").map(Number);
    return new Date(y, m - 1, d);
  }

  function addDays(text, days) {
    const date = parseDay(text);
    date.setDate(date.getDate() + days);
    return dayString(date);
  }

  // Whole days from one date to another (counted in UTC, so clock changes don't matter).
  function daysBetween(from, to) {
    const [a, b] = [from, to].map(t => {
      const [y, m, d] = t.split("-").map(Number);
      return Date.UTC(y, m - 1, d);
    });
    return Math.round((b - a) / 86400000);
  }

  // ---------- random numbers ----------
  // makeRng(42) always gives the same "random" numbers: the tests use this.
  // The app uses Math.random.

  function makeRng(seed) {
    let a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function shuffle(list, rng) {
    for (let i = list.length - 1; i > 0; i--) {
      const j = Math.floor(rng() * (i + 1));
      [list[i], list[j]] = [list[j], list[i]];
    }
    return list;
  }

  function pick(list, rng) {
    return list[Math.floor(rng() * list.length)];
  }

  // ---------- content ----------

  // topic: null (all topics), one topic name, or a list of topic names.
  function inTopic(entries, topic) {
    if (topic == null) return entries.slice();
    const wanted = new Set(typeof topic === "string" ? [topic] : topic);
    return entries.filter(e => wanted.has(e.topic));
  }

  // Turn a flashcard into a multiple choice question (same as content.card_to_mcq).
  // The 3 wrong answers come from other cards in the same topic, so they look believable.
  function cardToMcq(card, allCards, rng) {
    let others = allCards.filter(c => c.topic === card.topic && c.id !== card.id);
    if (others.length < 3) others = allCards.filter(c => c.id !== card.id);
    const askForTerm = rng() < 0.5;
    const field = askForTerm ? "term" : "definition";
    const wrong = [];
    for (const other of shuffle(others.slice(), rng)) {
      const text = other[field];
      if (text !== card[field] && !wrong.includes(text)) wrong.push(text);
      if (wrong.length === 3) break;
    }
    const options = shuffle(wrong.concat([card[field]]), rng);
    return {
      id: card.id,
      topic: card.topic,
      term: card.term,
      question: askForTerm
        ? `Which term matches this definition?\n\n"${card.definition}"`
        : `What does "${card.term}" mean?`,
      options,
      answer: options.indexOf(card[field]),
      explain: `${card.term}: ${card.definition}`,
      example: card.example || "",
      funny: card.funny || "",
    };
  }

  // ---------- progress ----------

  function emptyProgress() {
    return {
      version: SAVE_VERSION,
      items: {},      // per flashcard / MCQ: {box, right, wrong, last, due}
      recent: {},     // per topic: last 30 answers, 1 = right, 0 = wrong (exam: fraction)
      exam: {},       // per exam question: {best, last, out_of, attempts, date}
      sessions: [],   // finished sessions
      days: {},       // answers per date (for the streak)
      sorter: { items: {}, best_combo: 0 },
      settings: { funny: true },
      updated: 0,     // when it was last saved (milliseconds), used when joining two copies
    };
  }

  // Fill in anything missing, e.g. from an older or damaged save.
  function normalise(data) {
    const fresh = emptyProgress();
    if (!data || typeof data !== "object" || Array.isArray(data)) return fresh;
    for (const key of Object.keys(fresh)) {
      const want = fresh[key], have = data[key];
      const sameKind = Array.isArray(want) ? Array.isArray(have)
        : typeof have === typeof want && have !== null && !Array.isArray(have);
      if (!sameKind) data[key] = want;
    }
    if (typeof data.sorter.items !== "object" || data.sorter.items === null) data.sorter.items = {};
    if (typeof data.sorter.best_combo !== "number") data.sorter.best_combo = 0;
    for (const [k, v] of Object.entries(fresh.settings)) {
      if (!(k in data.settings)) data.settings[k] = v;
    }
    return data;
  }

  function strengthLabel(accuracy, answers) {
    if (answers < 5) return answers === 0 ? "Not started" : "Just started";
    if (accuracy >= 0.75) return "Strong";
    if (accuracy >= 0.5) return "Getting there";
    return "Needs work";
  }

  // 0 to 1. A topic he has never tried counts as weak, not strong.
  function topicScore(accuracy, seen, total) {
    if (total === 0) return 1;
    return 0.7 * (accuracy || 0) + 0.3 * (seen / total);
  }

  class Progress {
    /* data: a saved progress object (or null for a fresh start).
       today: a function giving today's date as "2027-04-27" (tests pass a fake one).
       onSave: called with the data after every answer, to store it. */
    constructor(data, today, onSave) {
      this.data = normalise(data);
      this._today = today || (() => dayString(new Date()));
      this.onSave = onSave || (() => {});
    }

    today() { return this._today(); }
    save() { this.data.updated = Date.now(); this.onSave(this.data); }

    setting(name, fallback) {
      return name in this.data.settings ? this.data.settings[name] : fallback;
    }
    setSetting(name, value) { this.data.settings[name] = value; this.save(); }

    item(id) { return this.data.items[id] || null; }

    isDue(id) {
      const state = this.item(id);
      return state === null || state.due <= this.today();
    }

    // Flashcard or multiple choice answer: moves the card between boxes.
    recordAnswer(id, topic, correct) {
      const today = this.today();
      const state = this.data.items[id] ||
        (this.data.items[id] = { box: 1, right: 0, wrong: 0, last: null, due: null });
      if (correct) {
        state.right += 1;
        state.box = Math.min(5, state.box + 1);
      } else {
        state.wrong += 1;
        state.box = 1;
      }
      state.last = today;
      state.due = addDays(today, BOX_WAIT_DAYS[state.box]);
      this._remember(topic, correct ? 1 : 0);
    }

    // Self-marked exam answer, e.g. got 3 out of 4.
    recordExam(id, topic, got, outOf) {
      const state = this.data.exam[id] ||
        (this.data.exam[id] = { best: 0, last: 0, out_of: outOf, attempts: 0 });
      state.attempts += 1;
      state.last = got;
      state.best = Math.max(state.best, got);
      state.out_of = outOf;
      state.date = this.today();
      this._remember(topic, outOf ? Math.round((got / outOf) * 100) / 100 : 0);
    }

    _remember(topic, score) {
      const recent = this.data.recent[topic] || (this.data.recent[topic] = []);
      recent.push(score);
      if (recent.length > RECENT_ANSWERS) recent.splice(0, recent.length - RECENT_ANSWERS);
      this._countToday();
    }

    _countToday() {
      const day = this.today();
      this.data.days[day] = (this.data.days[day] || 0) + 1;
    }

    sortItem(id) { return this.data.sorter.items[id] || null; }

    recordSort(id, correct) {
      const state = this.data.sorter.items[id] ||
        (this.data.sorter.items[id] = { right: 0, wrong: 0 });
      state[correct ? "right" : "wrong"] += 1;
      this._countToday();
    }

    // Keep his longest combo ever. Returns true if this round beat it.
    recordSortRound(bestCombo) {
      if (bestCombo > this.data.sorter.best_combo) {
        this.data.sorter.best_combo = bestCombo;
        return true;
      }
      return false;
    }

    logSession(mode, topic, correct, total, missed) {
      this.data.sessions.push({
        date: this.today(), t: Date.now(), mode, topic: topic || "All topics",
        correct, total, missed,
      });
      if (this.data.sessions.length > SESSIONS_KEPT) {
        this.data.sessions.splice(0, this.data.sessions.length - SESSIONS_KEPT);
      }
    }

    answeredToday() { return this.data.days[this.today()] || 0; }

    // Days in a row with at least one answer. Not practised yet today? Yesterday's streak still counts.
    streak() {
      let day = this.today();
      if (!this.data.days[day]) day = addDays(day, -1);
      let count = 0;
      while (this.data.days[day] > 0) {
        count += 1;
        day = addDays(day, -1);
      }
      return count;
    }

    // One row per topic, for the home and progress screens.
    topicReport(bank, subject) {
      return subject.topics.map(topic => {
        const allIds = bank.flashcards.filter(c => c.topic === topic).map(c => c.id)
          .concat(bank.mcqs.filter(q => q.topic === topic).map(q => q.id));
        const examQs = bank.exam.filter(q => q.topic === topic);
        const seen = allIds.filter(id => this.item(id));
        const mastered = seen.filter(id => this.item(id).box >= MASTERED_BOX);
        const recent = this.data.recent[topic] || [];
        const accuracy = recent.length ? recent.reduce((a, b) => a + b, 0) / recent.length : null;
        const tried = examQs.filter(q => this.data.exam[q.id]);
        const weak = seen.filter(id => {
          const s = this.item(id);
          return s.box === 1 || s.wrong > s.right;
        });
        return {
          topic,
          total: allIds.length,
          seen: seen.length,
          mastered: mastered.length,
          accuracy,
          answers: recent.length,
          exam_got: tried.reduce((sum, q) => sum + this.data.exam[q.id].best, 0),
          exam_tried: tried.reduce((sum, q) => sum + q.marks, 0),
          exam_total: examQs.length,
          exam_done: tried.length,
          weak_ids: weak,
          label: strengthLabel(accuracy, recent.length),
          score: topicScore(accuracy, seen.length, allIds.length),
        };
      });
    }

    // The topics most in need of practice (opt-in topics like Exam Skills left out).
    weakestTopics(bank, subject, howMany = 2, includeOptIn = false) {
      const optIn = new Set(subject.opt_in_topics || []);
      const rows = this.topicReport(bank, subject)
        .filter(r => includeOptIn || !optIn.has(r.topic));
      rows.sort((a, b) => a.score - b.score);
      return rows.slice(0, howMany).map(r => r.topic);
    }

    // Terms he keeps getting wrong, worst first.
    trickiest(bank, howMany = 8) {
      const names = new Map(bank.flashcards.map(c => [c.id, c.term]));
      return Object.entries(this.data.items)
        .filter(([id, s]) => names.has(id) && s.wrong > 0)
        .map(([id, s]) => ({ score: s.wrong - s.right, name: names.get(id) }))
        .sort((a, b) => b.score - a.score || (a.name < b.name ? 1 : -1))
        .slice(0, howMany)
        .map(x => x.name);
    }
  }

  // ---------- choosing questions (engine/scheduler.py) ----------

  // Order: 1. got wrong last time  2. never seen  3. due for review  4. the rest (due soonest first).
  function choose(entries, progress, howMany, rng) {
    const groups = { 1: [], 2: [], 3: [], 4: [] };
    for (const entry of entries) {
      const state = progress.item(entry.id);
      if (state === null) groups[2].push(entry);
      else if (progress.isDue(entry.id) && state.box === 1) groups[1].push(entry);
      else if (progress.isDue(entry.id)) groups[3].push(entry);
      else groups[4].push(entry);
    }
    const chosen = [];
    for (const n of [1, 2, 3, 4]) {
      const group = shuffle(groups[n], rng);
      if (n === 4) group.sort((a, b) => (progress.item(a.id).due < progress.item(b.id).due ? -1
        : progress.item(a.id).due > progress.item(b.id).due ? 1 : 0));
      chosen.push(...group);
    }
    return chosen.slice(0, howMany);
  }

  // Exam questions: never tried first, then the ones he scored lowest on.
  function chooseExam(questions, progress, howMany, rng) {
    const keyed = questions.map(q => {
      const s = progress.data.exam[q.id];
      return { q, key: s ? [1, s.best / Math.max(1, s.out_of), rng()] : [0, rng(), 0] };
    });
    keyed.sort((a, b) => {
      for (let i = 0; i < 3; i++) if (a.key[i] !== b.key[i]) return a.key[i] - b.key[i];
      return 0;
    });
    return keyed.slice(0, howMany).map(k => k.q);
  }

  // ---------- sessions (engine/session.py) ----------

  const MODES = {
    mixed: "Quick mix",
    flashcards: "Flashcards",
    mcq: "Multiple choice",
    exam: "Exam questions",
    sort: "Sorting game",
  };

  function topicsLabel(topic, subject) {
    if (topic == null) return "All topics";
    if (typeof topic === "string") return topic;
    const set = new Set(topic);
    const ordered = subject.topics.filter(t => set.has(t));
    const main = subject.topics.filter(t => !(subject.opt_in_topics || []).includes(t));
    if (ordered.join("|") === main.join("|")) return "All topics";
    if (ordered.join("|") === subject.topics.join("|")) {
      return "All topics + " + subject.opt_in_topics.join(", ");
    }
    return ordered.join(", ");
  }

  function cardsAndMcqs(bank, subject, topic, onlyIds) {
    let cards = inTopic(bank.flashcards, topic);
    let mcqs = inTopic(bank.mcqs, topic);
    if (topic == null) {   // "All topics" leaves out opt-in topics such as Exam Skills
      const optIn = new Set(subject.opt_in_topics || []);
      cards = cards.filter(c => !optIn.has(c.topic));
      mcqs = mcqs.filter(q => !optIn.has(q.topic));
    }
    if (onlyIds) {
      const only = new Set(onlyIds);
      cards = cards.filter(c => only.has(c.id));
      mcqs = mcqs.filter(q => only.has(q.id));
    }
    return [cards, mcqs];
  }

  // How many different questions a session with these choices could use.
  function available(bank, subject, mode, topic) {
    if (mode === "exam") return inTopic(bank.exam, topic).length;
    const [cards, mcqs] = cardsAndMcqs(bank, subject, topic, null);
    return mode === "flashcards" ? cards.length : cards.length + mcqs.length;
  }

  function q(kind, data) { return { kind, id: data.id, topic: data.topic, data }; }

  // Make a new Session. Returns null if there are no questions for that choice.
  function buildSession(bank, subject, progress, mode, topic, size, rng, onlyIds) {
    size = Math.max(1, Math.min(parseInt(size, 10) || 10, MAX_SIZE));
    const [cards, mcqs] = cardsAndMcqs(bank, subject, topic, onlyIds || null);
    const questions = [];
    if (mode === "flashcards") {
      for (const card of choose(cards, progress, size, rng)) questions.push(q("flashcard", card));
    } else if (mode === "mcq") {
      for (const e of choose(mcqs.concat(cards), progress, size, rng)) {
        questions.push(q("mcq", "term" in e ? cardToMcq(e, bank.flashcards, rng) : e));
      }
    } else if (mode === "mixed") {
      for (const e of choose(mcqs.concat(cards), progress, size, rng)) {
        if ("term" in e && rng() < 0.5) questions.push(q("flashcard", e));
        else if ("term" in e) questions.push(q("mcq", cardToMcq(e, bank.flashcards, rng)));
        else questions.push(q("mcq", e));
      }
    } else if (mode === "exam") {
      for (const e of chooseExam(inTopic(bank.exam, topic), progress, size, rng)) {
        questions.push(q("exam", e));
      }
    } else {
      throw new Error("unknown mode " + mode);
    }
    if (!questions.length) return null;
    const session = new Session(questions, progress, mode, topic, subject);
    session.onlyIds = onlyIds || null;   // so "Go again" repeats the same choice
    return session;
  }

  // A short name for the "have another look at these" list.
  function shortName(question) {
    const d = question.data;
    if ("term" in d) return d.term;
    const text = d.question.replace(/\n/g, " ");
    return text.length <= 90 ? text : text.slice(0, 87) + "...";
  }

  class Session {
    constructor(questions, progress, mode, topic, subject) {
      this.queue = questions.slice();
      this.progress = progress;
      this.mode = mode;
      this.topic = topic;
      this.subject = subject;
      this.firstGo = questions.length;   // number of different questions
      this.done = 0;                     // answers given, including second goes
      this.correct = 0;                  // right first time
      this.marks = 0;
      this.marksAvailable = 0;
      this.missed = [];
      this.retried = new Set();
      this.finished = false;
      this.onlyIds = null;
    }

    current() { return this.queue[0] || null; }
    isRetry() { const c = this.current(); return c !== null && this.retried.has(c.id); }
    positionText() { return `Question ${this.done + 1} of ${this.done + this.queue.length}`; }
    fractionDone() {
      const total = this.done + this.queue.length;
      return total ? this.done / total : 1;
    }

    // Flashcard or multiple choice: correct is true/false. Saves straight away.
    answer(correct) {
      const question = this.queue.shift();
      this.done += 1;
      if (!this.retried.has(question.id)) {   // second goes are practice only, not recorded
        this.progress.recordAnswer(question.id, question.topic, correct);
        if (correct) {
          this.correct += 1;
        } else {
          this.missed.push(shortName(question));
          this.retried.add(question.id);
          this.queue.splice(Math.min(RETRY_GAP, this.queue.length), 0, question);
        }
      }
      this._afterAnswer();
    }

    answerExam(got) {
      const question = this.queue.shift();
      this.done += 1;
      const outOf = question.data.marks;
      got = Math.max(0, Math.min(got, outOf));
      this.progress.recordExam(question.id, question.topic, got, outOf);
      this.marks += got;
      this.marksAvailable += outOf;
      if (got * 2 < outOf) this.missed.push(shortName(question));
      else this.correct += 1;
      this._afterAnswer();
    }

    _afterAnswer() {
      if (!this.queue.length) this.finish();
      else this.progress.save();
    }

    // Ends the session (at the end, or early). Safe to call twice.
    finish() {
      if (this.finished) return this.summary();
      this.finished = true;
      const result = this.summary();
      if (this.done) {
        this.progress.logSession(this.mode, topicsLabel(this.topic, this.subject),
          result.got, result.out_of, result.missed);
      }
      this.progress.save();
      return result;
    }

    summary() {
      if (this.mode === "exam") {
        return { mode: "exam", got: this.marks, out_of: this.marksAvailable,
          missed: this.missed.slice() };
      }
      const retriesLeft = this.queue.filter(x => this.retried.has(x.id)).length;
      const secondGoesDone = this.retried.size - retriesLeft;
      return { mode: this.mode, got: this.correct, out_of: this.done - secondGoesDone,
        missed: this.missed.slice() };
    }
  }

  // ---------- marking help (engine/marking.py) ----------

  const STOPWORDS = new Set(`
    a an the and or but if so as of to in on at by for from with without into onto
    is are was were be been being it its this that these those there their they them
    can could may might will would should must have has had do does did not no
    which who whom whose what when where why how than then also more most less very
    eg e.g example such other some any all each every own make makes made able
  `.split(/\s+/).filter(Boolean));

  function words(text) { return text.toLowerCase().match(/[a-z]+/g) || []; }

  // The first command word in the question (Describe, Outline...) and its tip.
  function commandTip(questionText, marking) {
    const tips = marking.command_words || {};
    for (const word of words(questionText)) if (word in tips) return tips[word];
    return "";
  }

  // Meaningful words, cut to 5 letters so "deadline"/"deadlines" match.
  function keyWords(text, marking) {
    const ignore = new Set((marking.ignore_words || []).map(w => w.toLowerCase()));
    return new Set(words(text)
      .filter(w => w.length >= 4 && !STOPWORDS.has(w) && !ignore.has(w))
      .map(w => w.slice(0, 5)));
  }

  // For each marking point: does his typed answer seem to cover it?
  // Yes when at least half its key words are in the answer (and at least 2).
  function suggestTicks(answer, points, marking) {
    const answerWords = keyWords(answer, marking);
    return points.map(point => {
      const pw = keyWords(point, marking);
      let overlap = 0;
      for (const w of pw) if (answerWords.has(w)) overlap += 1;
      const needed = Math.min(pw.size, Math.max(2, Math.floor((pw.size + 1) / 2)));
      return pw.size > 0 && overlap >= needed;
    });
  }

  function examScore(ticks, maxMarks) {
    return Math.min(ticks.filter(Boolean).length, maxMarks);
  }

  // Each point is one tick box. A development is a second box (+1) under it.
  function checklistLines(question) {
    const lines = [];
    for (const p of question.points) {
      lines.push({ text: p.point, develop: false });
      if (p.develop) lines.push({ text: p.develop, develop: true });
    }
    return lines;
  }

  // A development can only be ticked if the point it develops is ticked.
  function suggestChecklistTicks(answer, lines, marking) {
    const ticks = suggestTicks(answer, lines.map(l => l.text), marking);
    lines.forEach((line, i) => { if (line.develop && i > 0 && !ticks[i - 1]) ticks[i] = false; });
    return ticks;
  }

  // ---------- revision page (engine/revision.py) ----------

  const OTHER = "Other key terms";

  // revisionTopics: the contents of revision_topics.json. Returns
  // [{topic, name, groups: [{name, regex}]}] in course order.
  function revisionUnits(subject, revisionTopics) {
    const given = new Map();
    for (const unit of (revisionTopics.units || [])) {
      given.set(unit.topic, {
        name: unit.name || unit.topic,
        groups: (unit.groups || []).map(g => ({ name: g.name, regex: new RegExp(g.pattern, "i") })),
      });
    }
    return subject.topics.map(topic => {
      const u = given.get(topic) || { name: topic, groups: [] };
      return { topic, name: u.name, groups: u.groups };
    });
  }

  // "Spot it" cards etc. are for quizzes only, not the revision page.
  function isKeyTerm(card, subject) {
    const term = card.term.toLowerCase();
    return !(subject.not_key_terms || []).some(p => term.startsWith(p.toLowerCase()));
  }

  function topicOf(card, units) {
    const unit = units.find(u => u.topic === card.topic);
    const groups = unit ? unit.groups : [];
    for (const text of [card.term, card.definition]) {
      for (const g of groups) if (g.regex.test(text)) return g.name;
    }
    return OTHER;
  }

  // [{topic, name, groups: [{name, cards (A-Z)}]}], empty groups left out.
  function revisionIndex(cards, subject, units) {
    return units.map(unit => {
      const found = new Map(unit.groups.map(g => [g.name, []]));
      found.set(OTHER, []);
      for (const card of cards) {
        if (card.topic === unit.topic && isKeyTerm(card, subject)) {
          found.get(topicOf(card, units)).push(card);
        }
      }
      const groups = [];
      for (const [name, list] of found) {
        if (list.length) {
          list.sort((a, b) => a.term.toLowerCase().localeCompare(b.term.toLowerCase()));
          groups.push({ name, cards: list });
        }
      }
      return { topic: unit.topic, name: unit.name, groups };
    });
  }

  // Key terms whose term or definition contains the text. Term matches first.
  function searchTerms(cards, subject, text) {
    text = text.trim().toLowerCase();
    if (!text) return [];
    return cards
      .filter(c => isKeyTerm(c, subject) &&
        (c.term.toLowerCase().includes(text) || c.definition.toLowerCase().includes(text)))
      .sort((a, b) => {
        const am = a.term.toLowerCase().includes(text) ? 0 : 1;
        const bm = b.term.toLowerCase().includes(text) ? 0 : 1;
        return am - bm || a.term.toLowerCase().localeCompare(b.term.toLowerCase());
      });
  }

  // ---------- the sorting game (engine/game.py) ----------

  function shortText(text, length = 70) {
    text = text.split(/\s+/).filter(Boolean).join(" ");
    return text.length <= length ? text : text.slice(0, length - 3).trimEnd() + "...";
  }

  class SortRound {
    // Statements he got wrong before come first, then unseen ones, then the rest.
    constructor(sorter, progress, rng, size = SORT_ROUND_SIZE) {
      this.sorter = sorter;
      this.progress = progress;
      this.tips = Object.fromEntries(sorter.bins.map(b => [b.name, b.tip || ""]));
      const missed = [], unseen = [], rest = [];
      for (const item of sorter.items) {
        const s = progress.sortItem(item.id);
        if (s === null) unseen.push(item);
        else if (s.wrong >= s.right) missed.push(item);
        else rest.push(item);
      }
      this.queue = [missed, unseen, rest].flatMap(g => shuffle(g, rng)).slice(0, Math.max(1, size));
      this.index = 0;
      this.got = 0;
      this.combo = 0;
      this.bestCombo = 0;
      this.missed = [];
      this.finished = false;
      this.newBest = false;
    }

    current() { return this.index < this.queue.length ? this.queue[this.index] : null; }
    positionText() { return `${Math.min(this.index + 1, this.queue.length)} of ${this.queue.length}`; }
    fractionDone() { return this.index / this.queue.length; }

    answer(binName) {
      const item = this.current();
      const correct = binName === item.answer;
      if (correct) {
        this.got += 1;
        this.combo += 1;
        this.bestCombo = Math.max(this.bestCombo, this.combo);
      } else {
        this.combo = 0;
        this.missed.push(`${shortText(item.text)}  ->  ${item.answer}`);
      }
      this.progress.recordSort(item.id, correct);
      this.progress.save();
      this.index += 1;
      return { correct, answer: item.answer, why: item.why || this.tips[item.answer] || "",
        combo: this.combo };
    }

    finish() {
      const done = this.index;
      if (!this.finished) {
        this.finished = true;
        if (done) {
          this.newBest = this.progress.recordSortRound(this.bestCombo);
          this.progress.logSession("sort", this.sorter.title, this.got, done, this.missed);
        }
        this.progress.save();
      }
      let note = `Best combo this round: ${this.bestCombo} in a row.`;
      if (this.newBest) note += "  New personal best!";
      return { mode: "sort", got: this.got, out_of: done, missed: this.missed.slice(), note };
    }
  }

  // ---------- joining two copies of his progress ----------
  /* Used when his progress comes back from his Claude account, or when he pastes
     a backup code from another device. Nothing is ever lost:
     - a card or question: keep the copy where he has answered it more times
     - answers per day and best combo: keep the bigger number
     - sessions: keep both lists (without doubles)
     - settings: keep the copy saved most recently */
  function answered(s) { return s ? (s.right || 0) + (s.wrong || 0) : -1; }

  function mergeProgress(a, b) {
    a = normalise(JSON.parse(JSON.stringify(a)));
    b = normalise(JSON.parse(JSON.stringify(b)));
    const out = emptyProgress();

    for (const id of new Set([...Object.keys(a.items), ...Object.keys(b.items)])) {
      const x = a.items[id], y = b.items[id];
      out.items[id] = answered(y) > answered(x) ||
        (answered(y) === answered(x) && (y.last || "") > (x.last || "")) ? y : x;
    }
    for (const id of new Set([...Object.keys(a.exam), ...Object.keys(b.exam)])) {
      const x = a.exam[id], y = b.exam[id];
      out.exam[id] = !x || (y && y.attempts > x.attempts) ? y : x;
    }
    for (const id of new Set([...Object.keys(a.sorter.items), ...Object.keys(b.sorter.items)])) {
      const x = a.sorter.items[id], y = b.sorter.items[id];
      out.sorter.items[id] = answered(y) > answered(x) ? y : x;
    }
    out.sorter.best_combo = Math.max(a.sorter.best_combo, b.sorter.best_combo);

    for (const day of new Set([...Object.keys(a.days), ...Object.keys(b.days)])) {
      out.days[day] = Math.max(a.days[day] || 0, b.days[day] || 0);
    }
    for (const topic of new Set([...Object.keys(a.recent), ...Object.keys(b.recent)])) {
      const x = a.recent[topic] || [], y = b.recent[topic] || [];
      out.recent[topic] = (y.length > x.length ? y : x).slice();
    }

    const seen = new Set();
    const key = s => [s.t || "", s.date, s.mode, s.topic, s.correct, s.total].join("|");
    for (const s of a.sessions.concat(b.sessions)) {
      if (!seen.has(key(s))) { seen.add(key(s)); out.sessions.push(s); }
    }
    out.sessions.sort((x, y) => (x.date < y.date ? -1 : x.date > y.date ? 1 : (x.t || 0) - (y.t || 0)));
    if (out.sessions.length > SESSIONS_KEPT) out.sessions.splice(0, out.sessions.length - SESSIONS_KEPT);

    out.settings = Object.assign({}, (b.updated > a.updated ? b : a).settings);
    out.updated = Math.max(a.updated, b.updated);
    return out;
  }

  // ---------- backup codes (to move progress between devices by copy and paste) ----------

  const CODE_PREFIX = "HADMIN1:";

  function toBackupCode(data) {
    const bytes = new TextEncoder().encode(JSON.stringify(data));
    let binary = "";
    for (let i = 0; i < bytes.length; i += 0x8000) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    }
    return CODE_PREFIX + btoa(binary);
  }

  // Returns the progress in the code, or null if it isn't a valid code.
  function fromBackupCode(code) {
    code = (code || "").replace(/\s+/g, "");
    if (!code.startsWith(CODE_PREFIX)) return null;
    try {
      const binary = atob(code.slice(CODE_PREFIX.length));
      const bytes = Uint8Array.from(binary, ch => ch.charCodeAt(0));
      const data = JSON.parse(new TextDecoder().decode(bytes));
      if (!data || typeof data !== "object" || typeof data.items !== "object") return null;
      return normalise(data);
    } catch (err) {
      return null;
    }
  }

  // ---------- the exam countdown ----------

  function countdownText(subject, today) {
    if (!subject.exam_date) return "";
    const days = daysBetween(today, subject.exam_date);
    const name = subject.exam_name ? subject.exam_name[0].toUpperCase() + subject.exam_name.slice(1)
      : "Exam";
    const when = parseDay(subject.exam_date).toLocaleDateString("en-GB",
      { weekday: "long", day: "numeric", month: "long" });
    if (days > 1) return `${name} in ${days} days (${when})`;
    if (days === 1) return `${name} is TOMORROW. Quick 10 then sleep!`;
    if (days === 0) return `${name} is TODAY. You've got this.`;
    return subject.after_exam_message || "Exam done. Well played.";
  }

  const Logic = {
    BOX_WAIT_DAYS, MASTERED_BOX, RECENT_ANSWERS, MAX_SIZE, RETRY_GAP, SORT_ROUND_SIZE,
    SESSIONS_KEPT, MODES, OTHER,
    dayString, addDays, daysBetween, makeRng, shuffle, pick,
    inTopic, cardToMcq, emptyProgress, normalise, strengthLabel, topicScore, Progress,
    choose, chooseExam, topicsLabel, available, buildSession, Session,
    commandTip, keyWords, suggestTicks, examScore, checklistLines, suggestChecklistTicks,
    revisionUnits, isKeyTerm, topicOf, revisionIndex, searchTerms,
    shortText, SortRound, mergeProgress, toBackupCode, fromBackupCode, countdownText,
  };

  if (typeof module !== "undefined" && module.exports) module.exports = Logic;
  else root.Logic = Logic;
})(typeof window !== "undefined" ? window : globalThis);
