import { createContext, useContext, useEffect, useState, type ComponentProps } from "react";

/** Whether something that was changed on the page is still on its way to the server. */
export const Saving = createContext(false);

/** `value`, or what was picked instead, until `value` is another one or nothing is being saved any more. */
function useHeld<T>(value: T): [T, (picked: T) => void] {
  const saving = useContext(Saving);
  const [picked, setPicked] = useState<{ value: T } | null>(null);
  useEffect(() => setPicked(null), [value]);
  useEffect(() => {
    if (!saving) setPicked(null);
  }, [saving]);
  return [picked ? picked.value : value, (next) => setPicked({ value: next })];
}

/** A list that shows what was picked from the press on, and not first when the server has answered. */
export function Choose({ value, onChange, ...rest }: ComponentProps<"select">) {
  const [shown, hold] = useHeld(value);
  return (
    <select
      {...rest}
      value={shown}
      onChange={(e) => {
        hold(e.target.value);
        onChange?.(e);
      }}
    />
  );
}

/** A box to tick that does the same. */
export function Tick({ checked, onChange, ...rest }: Omit<ComponentProps<"input">, "type">) {
  const [shown, hold] = useHeld(checked);
  return (
    <input
      {...rest}
      type="checkbox"
      checked={shown}
      onChange={(e) => {
        hold(e.target.checked);
        onChange?.(e);
      }}
    />
  );
}
