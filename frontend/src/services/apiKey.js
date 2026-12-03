import { useSyncExternalStore } from 'react';

/**
 * The API key for a backend that requires one on changes (its API_KEYS setting).
 *
 * No key is ever part of the build. The user enters one when the server refuses a
 * change without it (see ApiKeyPrompt), and it is kept in sessionStorage: it lasts
 * until the tab is closed and is not shared with other tabs. Where sessionStorage
 * is unavailable, it is kept in memory until the page is reloaded.
 */

export const API_KEY_HEADER = 'X-API-Key';
const STORAGE_KEY = 'intelliclaim.apiKey';

let memoryKey = null;
const keyListeners = new Set();

// While the user is being asked: { rejected, promise, resolve }.
let prompt = null;
const promptListeners = new Set();

const notify = (listeners) => listeners.forEach((listener) => listener());

/** The saved key, or null. */
export function getApiKey() {
  try {
    return window.sessionStorage.getItem(STORAGE_KEY) ?? memoryKey;
  } catch {
    return memoryKey;
  }
}

export function saveApiKey(key) {
  memoryKey = null;
  try {
    window.sessionStorage.setItem(STORAGE_KEY, key);
  } catch {
    memoryKey = key;
  }
  notify(keyListeners);
}

export function forgetApiKey() {
  memoryKey = null;
  try {
    window.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // Nothing was stored there.
  }
  notify(keyListeners);
}

/**
 * Asks the user for a key through the mounted ApiKeyPrompt. Resolves with the key
 * they save, or null when they cancel or no prompt is mounted (so a request never
 * waits on a question nobody can see). Requests refused at the same time share one
 * prompt; `rejected` means the server refused the key that was sent.
 */
export function requestApiKey({ rejected = false } = {}) {
  if (promptListeners.size === 0) return Promise.resolve(null);
  if (!prompt) {
    let resolve;
    const promise = new Promise((done) => {
      resolve = done;
    });
    prompt = { rejected, promise, resolve };
    notify(promptListeners);
  } else if (rejected && !prompt.rejected) {
    prompt = { ...prompt, rejected: true };
    notify(promptListeners);
  }
  return prompt.promise;
}

/** Answers the open prompt: saves `key` and resolves every waiting request with it, or with null to cancel. */
export function answerApiKeyPrompt(key) {
  const current = prompt;
  if (!current) return;
  prompt = null;
  if (key) saveApiKey(key);
  notify(promptListeners);
  current.resolve(key || null);
}

function subscribe(listeners) {
  return (listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  };
}

const subscribeToKey = subscribe(keyListeners);
const subscribeToPrompt = subscribe(promptListeners);
const getPrompt = () => prompt;
const noKey = () => null;

/** The saved key, kept up to date. */
export function useApiKey() {
  return useSyncExternalStore(subscribeToKey, getApiKey, noKey);
}

/** The open prompt ({ rejected }), or null. Subscribing is what lets requestApiKey ask. */
export function useApiKeyPrompt() {
  return useSyncExternalStore(subscribeToPrompt, getPrompt, getPrompt);
}
