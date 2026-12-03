function count(value) {
  return Number.isSafeInteger(value) && value >= 0 ? value : null;
}

function rate(value) {
  if (typeof value !== "string" || !value.trim()) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed >= 0 && parsed <= 10_000 ? parsed : null;
}

export function providerUsage(kind, env, { wireBytes, inputTextBytes = wireBytes, metadata, outcome = "received" }) {
  const embedding = kind === "embedding";
  const input = count(metadata?.promptTokenCount);
  const output = count(metadata?.candidatesTokenCount);
  const reasoning = count(metadata?.thoughtsTokenCount);
  const inputTokenEstimate = input === null && Number.isSafeInteger(inputTextBytes) && inputTextBytes > 0
    && (embedding || wireBytes === inputTextBytes) ? Math.ceil(inputTextBytes / 4) : null;
  const rateIn = rate(embedding ? env.SCIENTIFIC_EMBEDDING_USD_PER_MTOK : env.SCIENTIFIC_AI_INPUT_USD_PER_MTOK);
  const rateOut = embedding ? 0 : rate(env.SCIENTIFIC_AI_OUTPUT_USD_PER_MTOK);
  const billableInput = input ?? inputTokenEstimate;
  const billableOutput = embedding ? 0 : output === null ? null : output + (reasoning ?? 0);
  const estimatedUsd = rateIn === null || rateOut === null || billableInput === null || billableOutput === null || outcome !== "received"
    ? null : Number(((billableInput * rateIn + billableOutput * rateOut) / 1_000_000).toPrecision(8));
  return {
    provider: "ScrapeTx AI", kind, outcome, at: new Date().toISOString(), inputTokens: input, outputTokens: output,
    reasoningTokens: reasoning, totalTokens: count(metadata?.totalTokenCount),
    inputTokenEstimate, estimatedUsd, observedBillingUsd: null,
  };
}
