// Share one in-flight asynchronous request among concurrent callers.
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.AgroRequestSingleFlight = api;
})(typeof window !== 'undefined' ? window : globalThis, function () {
  function singleFlight(operation) {
    let pending = null;
    return function () {
      if (pending) return pending;
      pending = Promise.resolve()
        .then(() => operation.apply(this, arguments))
        .finally(() => { pending = null; });
      return pending;
    };
  }

  return { singleFlight };
});
