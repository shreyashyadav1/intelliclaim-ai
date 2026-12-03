import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach, beforeEach } from 'vitest';
import { answerApiKeyPrompt, forgetApiKey } from '../services/apiKey';
import { resetApiMock } from './mockApi';

// jsdom has no layout engine; stub the browser APIs that Recharts and the chat use.
if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = function scrollIntoView() {};
}
// jsdom has <dialog> without the methods that open and close it.
if (!HTMLDialogElement.prototype.showModal) {
  HTMLDialogElement.prototype.showModal = function showModal() {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function close() {
    this.open = false;
  };
}

beforeEach(() => {
  resetApiMock();
});

afterEach(() => {
  cleanup();
  // No API key prompt left open, and no saved key, for the next test.
  answerApiKeyPrompt(null);
  forgetApiKey();
});
