const normalizeGlob = (pattern) =>
  String(pattern ?? '')
    .trim()
    .replace(/\\/g, '/')
    .replace(/^(?:\.\/)+/, '')
    .replace(/^\/+/, '')
    .replace(/\/+/g, '/');

const compileGlobNfa = (norm) => {
  const states = [];
  let idx = 0;
  while (idx < norm.length) {
    const s = states.length;
    if (norm.startsWith('**/', idx)) {
      states.push(
        { eps: [s + 1, s + 3], step: null },
        { eps: [s + 2], step: { kind: 'any', next: s + 1 } },
        { eps: [], step: { kind: 'lit', ch: '/', next: s + 3 } },
      );
      idx += 3;
      continue;
    }
    if (norm.startsWith('**', idx)) {
      states.push({ eps: [s + 1], step: { kind: 'any', next: s } });
      idx += 2;
      continue;
    }
    const ch = norm[idx];
    if (ch === '*') {
      states.push({ eps: [s + 1], step: { kind: 'nonSlash', next: s } });
      idx += 1;
      continue;
    }
    if (ch === '?') {
      states.push({ eps: [], step: { kind: 'nonSlash', next: s + 1 } });
      idx += 1;
      continue;
    }
    states.push({ eps: [], step: { kind: 'lit', ch, next: s + 1 } });
    idx += 1;
  }
  return states;
};

const canConsumeChar = (step, ch) =>
  step.kind === 'any' || (step.kind === 'nonSlash' && ch !== '/') || (step.kind === 'lit' && step.ch === ch);

const matchSteps = (stepA, stepB, needSeg) => {
  if (stepA.kind === 'lit') {
    if (!canConsumeChar(stepB, stepA.ch)) {
      return [];
    }
    if (stepA.ch === '/') {
      return needSeg === 0 ? [[stepA.next, stepB.next, 1]] : [];
    }
    return [[stepA.next, stepB.next, 0]];
  }
  if (stepB.kind === 'lit') {
    return matchSteps(stepB, stepA, needSeg).map(([nb, na, ns]) => [na, nb, ns]);
  }
  const nonSlashMove = [[stepA.next, stepB.next, 0]];
  const slashMove =
    stepA.kind === 'any' && stepB.kind === 'any' && needSeg === 0
      ? [[stepA.next, stepB.next, 1]]
      : [];
  return [...nonSlashMove, ...slashMove];
};

const expandProductState = (nfaA, nfaB, a, b, needSeg) => {
  const nodeA = a < nfaA.length ? nfaA[a] : null;
  const nodeB = b < nfaB.length ? nfaB[b] : null;
  const epsA = nodeA ? nodeA.eps.map((na) => [na, b, needSeg]) : [];
  const epsB = nodeB ? nodeB.eps.map((nb) => [a, nb, needSeg]) : [];
  const joint =
    nodeA?.step && nodeB?.step ? matchSteps(nodeA.step, nodeB.step, needSeg) : [];
  return [...epsA, ...epsB, ...joint];
};

/**
 * Exact memoized glob intersection over globstar, globstar-slash, `*`, and `?`
 * (treating `[` literally), restricted to valid non-empty-segment relative paths.
 * @param {string} patA
 * @param {string} patB
 * @returns {boolean}
 */
export const globsOverlap = (patA, patB) => {
  const normA = normalizeGlob(patA);
  const normB = normalizeGlob(patB);
  if (normA.length === 0 || normB.length === 0) {
    return false;
  }
  const nfaA = compileGlobNfa(normA);
  const nfaB = compileGlobNfa(normB);
  const acceptA = nfaA.length;
  const acceptB = nfaB.length;
  const strideB = acceptB + 1;
  const visited = new Set();
  const stack = [[0, 0, 1]];

  while (stack.length > 0) {
    const [a, b, needSeg] = stack.pop();
    const key = (a * strideB + b) * 2 + needSeg;
    if (visited.has(key)) {
      continue;
    }
    visited.add(key);
    if (a === acceptA && b === acceptB && needSeg === 0) {
      return true;
    }
    expandProductState(nfaA, nfaB, a, b, needSeg).forEach((next) => stack.push(next));
  }
  return false;
};
