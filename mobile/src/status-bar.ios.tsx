import { useEffect } from 'react';
import { requireOptionalNativeModule } from 'expo';

// The iPhone's clock, network and battery, readable on the page's colour (modules/status-bar), whatever the phone's own
// light or dark mode. Optional: an Expo Go or older build without the module keeps iOS's default.
const native = requireOptionalNativeModule<{ setLight(light: boolean): Promise<void> }>('PaceforgeStatusBar');

export function PageStatusBar({ dark }: { dark: boolean }) {
  useEffect(() => { native?.setLight(dark).catch(() => {}); }, [dark]);
  return null;
}
