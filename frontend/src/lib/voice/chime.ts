export function chime(context: AudioContext) {
  [880, 1100].forEach((frequency, i) => {
    const tone = context.createOscillator(), gain = context.createGain();
    const start = context.currentTime + i * 0.075;
    tone.frequency.value = frequency;
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(0.045, start + 0.008);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.07);
    tone.connect(gain).connect(context.destination);
    tone.onended = () => { tone.disconnect(); gain.disconnect(); };
    tone.start(start); tone.stop(start + 0.075);
  });
}
