import { useState } from 'react';

import type { PasswordFieldConfig } from '../../../types/settings';
import { SECRET_PLACEHOLDER } from '../../../utils/settingsValues';

interface PasswordFieldProps {
  field: PasswordFieldConfig;
  /** `null` means "the stored value is cleared when this tab is saved". */
  value: string | null;
  onChange: (value: string | null) => void;
  disabled?: boolean;
  /**
   * Fetches the stored secret that a masked value stands for. The eye button
   * calls it the first time a masked field is shown; without it the mask stays.
   */
  onReveal?: () => Promise<string>;
}

const MASKED_PLACEHOLDER_TEXT = 'Saved. Show it with the eye, or type a new value.';

export const PasswordField = ({
  field,
  value,
  onChange,
  disabled,
  onReveal,
}: PasswordFieldProps) => {
  const [showPassword, setShowPassword] = useState(false);
  const [revealedValue, setRevealedValue] = useState<string | null>(null);
  const [isRevealing, setIsRevealing] = useState(false);
  const [confirmingReset, setConfirmingReset] = useState(false);
  // disabled prop is already computed by SettingsContent.getDisabledState()
  const isDisabled = disabled ?? false;

  // Three payload shapes reach this component:
  //  - "" and a stored value: the main settings tab, which also sends hasStoredValue and
  //    a masked preview; typing replaces the value on save.
  //  - SECRET_PLACEHOLDER: per-user override payloads; the value is only available through
  //    the reveal request.
  //  - null: the user pressed Reset; saving removes the stored value.
  const isCleared = value === null;
  const rawValue = typeof value === 'string' ? value : '';
  const isMasked = rawValue === SECRET_PLACEHOLDER;
  const storedInPayload = isMasked || field.hasStoredValue === true;
  const storedSecret = storedInPayload && !isCleared;
  const maskedPreview = field.maskedValue ?? '';
  const isTypingReplacement = !isMasked && rawValue !== '';
  const isRevealed = isMasked && revealedValue !== null;
  // Shown as read-only text so the key excerpt is visible without offering an edit path:
  // replacing or removing it takes a deliberate Reset or a typed value.
  const isReadOnlyMask = storedSecret && !isMasked && !isRevealed && !isTypingReplacement;
  let displayValue = rawValue;
  if (isMasked) {
    displayValue = revealedValue ?? '';
  } else if (isReadOnlyMask) {
    displayValue = maskedPreview || SECRET_PLACEHOLDER;
  }
  const isShowing = showPassword && !isReadOnlyMask && (!isMasked || isRevealed);
  const canReset = storedSecret && !isMasked && field.fromEnv !== true && !isDisabled;

  let placeholderText = field.placeholder;
  if (isMasked && !isRevealed) {
    placeholderText = MASKED_PLACEHOLDER_TEXT;
  }

  let statusKind: 'cleared' | 'replacing' | 'saved' | 'empty' = 'empty';
  if (isCleared) {
    statusKind = 'cleared';
  } else if (isTypingReplacement) {
    statusKind = 'replacing';
  } else if (storedSecret) {
    statusKind = 'saved';
  }

  const handleChange = (nextValue: string) => {
    setRevealedValue(null);
    onChange(nextValue);
  };

  const handleReset = () => {
    setConfirmingReset(false);
    setRevealedValue(null);
    setShowPassword(false);
    onChange(null);
  };

  /**
   * Show or hide the value. A saved secret is fetched on the first show; if that fails it stays
   * hidden.
   */
  const toggleVisibility = async () => {
    if (isShowing) {
      setShowPassword(false);
      return;
    }
    if (isMasked && !isRevealed && onReveal) {
      setIsRevealing(true);
      try {
        setRevealedValue(await onReveal());
        setShowPassword(true);
      } catch {
        // The secret stays hidden; nothing about it changed.
      } finally {
        setIsRevealing(false);
      }
      return;
    }
    setShowPassword(true);
  };

  const badgeBase =
    'inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium tracking-wide uppercase';
  const neutralButton =
    'inline-flex items-center rounded border border-(--border-muted) px-1.5 py-0.5 text-[10px] font-medium tracking-wide uppercase transition-colors hover:bg-(--hover-surface)';

  return (
    <div className="flex flex-col gap-1.5">
      <div className="relative">
        <input
          type={isReadOnlyMask || isShowing ? 'text' : 'password'}
          value={displayValue}
          onChange={(e) => handleChange(e.target.value)}
          placeholder={placeholderText}
          aria-label={field.label || field.placeholder || 'Password field'}
          readOnly={isReadOnlyMask}
          disabled={isDisabled}
          className="w-full rounded-lg border border-(--border-muted) bg-(--bg-soft) px-3 py-2 pr-10 text-sm transition-colors read-only:cursor-default read-only:bg-(--bg) focus:border-sky-500 focus:ring-2 focus:ring-sky-500/50 focus:outline-hidden disabled:cursor-not-allowed disabled:opacity-60"
        />
        {!isReadOnlyMask && (isTypingReplacement || isRevealed || onReveal) && (
          <button
            type="button"
            onClick={() => {
              void toggleVisibility();
            }}
            disabled={isDisabled || isRevealing}
            className="absolute top-1/2 right-2 -translate-y-1/2 rounded p-1 transition-colors hover:bg-(--hover-action) disabled:cursor-not-allowed disabled:opacity-60"
            tabIndex={-1}
            aria-label={isShowing ? 'Hide password' : 'Show password'}
          >
            {isShowing ? (
              <svg
                className="h-4 w-4 opacity-60"
                xmlns="http://www.w3.org/2000/svg"
                fill="none"
                viewBox="0 0 24 24"
                strokeWidth={1.5}
                stroke="currentColor"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M3.98 8.223A10.477 10.477 0 001.934 12C3.226 16.338 7.244 19.5 12 19.5c.993 0 1.953-.138 2.863-.395M6.228 6.228A10.45 10.45 0 0112 4.5c4.756 0 8.773 3.162 10.065 7.498a10.523 10.523 0 01-4.293 5.774M6.228 6.228L3 3m3.228 3.228l3.65 3.65m7.894 7.894L21 21m-3.228-3.228l-3.65-3.65m0 0a3 3 0 10-4.243-4.243m4.242 4.242L9.88 9.88"
                />
              </svg>
            ) : (
              <svg
                className="h-4 w-4 opacity-60"
                xmlns="http://www.w3.org/2000/svg"
                fill="none"
                viewBox="0 0 24 24"
                strokeWidth={1.5}
                stroke="currentColor"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M2.036 12.322a1.012 1.012 0 010-.639C3.423 7.51 7.36 4.5 12 4.5c4.638 0 8.573 3.007 9.963 7.178.07.207.07.431 0 .639C20.577 16.49 16.64 19.5 12 19.5c-4.638 0-8.573-3.007-9.963-7.178z"
                />
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"
                />
              </svg>
            )}
          </button>
        )}
      </div>

      {/* Status row. The stored excerpt lives in the input above; this row only carries
          state, the deliberate Reset, and hints. */}
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
        {statusKind === 'cleared' && (
          <>
            <span
              className={`${badgeBase} bg-zinc-200 text-zinc-700 dark:bg-zinc-500/20 dark:text-zinc-300`}
            >
              Not set
            </span>
            <span className="text-(--text-muted)">The saved value is removed when you save.</span>
          </>
        )}
        {statusKind === 'replacing' && (
          <>
            <span
              className={`${badgeBase} bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300`}
            >
              Pending Save
            </span>
            <span className="text-(--text-muted)">Saves when you press Save.</span>
          </>
        )}
        {statusKind === 'saved' && (
          <>
            <span
              className={`${badgeBase} bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300`}
            >
              <svg
                className="h-3 w-3"
                xmlns="http://www.w3.org/2000/svg"
                viewBox="0 0 20 20"
                fill="currentColor"
                aria-hidden="true"
              >
                <path
                  fillRule="evenodd"
                  d="M16.704 5.29a1 1 0 010 1.415l-7.5 7.5a1 1 0 01-1.415 0l-3.25-3.25a1 1 0 111.415-1.415l2.543 2.543 6.793-6.793a1 1 0 011.414 0z"
                  clipRule="evenodd"
                />
              </svg>
              {field.fromEnv ? 'Set by ENV' : 'Saved'}
            </span>
            {confirmingReset && (
              <>
                <button
                  type="button"
                  onClick={handleReset}
                  className={`${neutralButton} border-rose-300 text-rose-700 hover:bg-rose-50 dark:border-rose-500/40 dark:text-rose-300 dark:hover:bg-rose-500/10`}
                >
                  Confirm reset
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmingReset(false)}
                  className={`${neutralButton} text-(--text-muted)`}
                >
                  Cancel
                </button>
              </>
            )}
            {!confirmingReset && canReset && (
              <button
                type="button"
                onClick={() => setConfirmingReset(true)}
                className={`${neutralButton} text-(--text-muted)`}
              >
                Reset
              </button>
            )}
          </>
        )}
        {statusKind === 'empty' && (
          <span
            className={`${badgeBase} bg-rose-100 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300`}
          >
            <svg
              className="h-3 w-3"
              xmlns="http://www.w3.org/2000/svg"
              viewBox="0 0 20 20"
              fill="currentColor"
              aria-hidden="true"
            >
              <path
                fillRule="evenodd"
                d="M10 18a8 8 0 100-16 8 8 0 000 16zM8.28 7.22a.75.75 0 00-1.06 1.06L8.94 10l-1.72 1.72a.75.75 0 101.06 1.06L10 11.06l1.72 1.72a.75.75 0 101.06-1.06L11.06 10l1.72-1.72a.75.75 0 00-1.06-1.06L10 8.94 8.28 7.22z"
                clipRule="evenodd"
              />
            </svg>
            Not set
          </span>
        )}
      </div>
    </div>
  );
};
