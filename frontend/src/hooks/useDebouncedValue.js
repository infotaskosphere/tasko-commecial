import { useEffect, useState } from 'react';

// What was typed, once the typing pauses: a search box asks the server once, not on every letter.
// Clearing the box takes effect at once, so a list that resets its search does not first load the old one.
export default function useDebouncedValue(value, ms = 300) {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    if (value === '') { setSettled(value); return undefined; }
    const timer = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return value === '' ? value : settled;
}
