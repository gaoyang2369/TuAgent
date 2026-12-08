/* global importScripts, createKws */
let detector;
const root = "/voice/kws/";
self.onmessage = ({ data }) => {
  try {
    if (typeof data === "string") {
      self.Module = {
        locateFile: (file) => root + file,
        onAbort: () => self.postMessage({ error: true }),
        onRuntimeInitialized() {
          try {
            const model = (part) => "./" + part + "-epoch-12-avg-2-chunk-16-left-64.onnx";
            detector = createKws(self.Module, {
              featConfig: { samplingRate: 16000, featureDim: 80 },
              modelConfig: { transducer: { encoder: model("encoder"), decoder: model("decoder"), joiner: model("joiner") },
                tokens: "./tokens.txt", provider: "cpu", modelType: "", numThreads: 1, debug: 0, modelingUnit: "cjkchar", bpeVocab: "" },
              maxActivePaths: 4, numTrailingBlanks: 1, keywordsScore: 1, keywordsThreshold: 0.25, keywords: data,
            });
            self.postMessage(detector.handle ? { ready: true } : { error: true });
          } catch { self.postMessage({ error: true }); }
        },
      };
      importScripts(root + "sherpa-onnx-kws.js", root + "sherpa-onnx-wasm-kws-main.js");
      return;
    }
    const stream = detector.createStream();
    let keyword = "";
    try {
      stream.acceptWaveform(16000, data);
      stream.acceptWaveform(16000, new Float32Array(6400));
      stream.inputFinished();
      while (detector.isReady(stream) && !keyword) {
        detector.decode(stream);
        keyword = detector.getResult(stream).keyword;
      }
    } finally { stream.free(); }
    self.postMessage({ keyword });
  } catch { self.postMessage({ error: true }); }
};
