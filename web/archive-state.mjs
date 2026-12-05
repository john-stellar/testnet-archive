// Shared state contract for same-origin, published archive data.
// A successful empty response is not the same as missing or malformed data.
export async function loadArchiveState(url, {
  load = fetch, parse, isEmpty, render
}) {
  const publish = (state, value) => {
    const result = {state, value};
    render(result);
    return result;
  };

  publish("loading");
  let response;
  try {
    response = await load(url, {signal: AbortSignal.timeout(15000)});
  } catch {
    return publish("unavailable");
  }

  if (!response.ok) {
    const unavailable = [404, 410, 429, 503, 504].includes(response.status);
    return publish(unavailable ? "unavailable" : "error");
  }

  let value, empty;
  try {
    value = parse(await response.json());
    empty = isEmpty(value);
  } catch (error) {
    if (error?.name === "AbortError" || error?.name === "TimeoutError") {
      return publish("unavailable");
    }
    return publish("error");
  }
  return publish(empty ? "empty" : "ready", value);
}
