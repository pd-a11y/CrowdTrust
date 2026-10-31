// Types for the package's js/ct.js (README: Motion).
interface CtProgress {
  finish(): void;
  stop(): void;
}

interface CtApi {
  glide(strip: Element | null): Animation | null;
  progress(el: Element | null, options?: { typical?: number; elapsed?: number }): CtProgress | null;
  reducedMotion(): boolean;
}

interface Window {
  CT: CtApi;
}

declare module '@ui/js/ct.js';
