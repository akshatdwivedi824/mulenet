// Small stroke icons (24px grid), inherit currentColor.
const I = ({ d, size = 16 }: { d: React.ReactNode; size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8}
       strokeLinecap="round" strokeLinejoin="round" aria-hidden>{d}</svg>
);

export const IconQueue = (p: { size?: number }) => <I {...p} d={<><path d="M8 6h13M8 12h13M8 18h13" /><circle cx="3.5" cy="6" r="1" /><circle cx="3.5" cy="12" r="1" /><circle cx="3.5" cy="18" r="1" /></>} />;
export const IconRings = (p: { size?: number }) => <I {...p} d={<><circle cx="5" cy="6" r="2.5" /><circle cx="19" cy="6" r="2.5" /><circle cx="12" cy="18" r="2.5" /><path d="M7 7.5l3.5 8.5M17 7.5l-3.5 8.5M7.5 6h9" /></>} />;
export const IconChart = (p: { size?: number }) => <I {...p} d={<><path d="M4 20V10M10 20V4M16 20v-7M22 20H2" /></>} />;
export const IconCash = (p: { size?: number }) => <I {...p} d={<><rect x="2" y="6" width="20" height="12" rx="2" /><circle cx="12" cy="12" r="2.5" /><path d="M6 10v4M18 10v4" /></>} />;
export const IconCoin = (p: { size?: number }) => <I {...p} d={<><circle cx="9" cy="9" r="6" /><path d="M15.5 9.5a6 6 0 1 1-6 6" /></>} />;
export const IconShop = (p: { size?: number }) => <I {...p} d={<><path d="M4 8h16l-1.5 12h-13z" /><path d="M9 8V6a3 3 0 0 1 6 0v2" /></>} />;
export const IconBuilding = (p: { size?: number }) => <I {...p} d={<><rect x="5" y="3" width="14" height="18" rx="1" /><path d="M9 7h1M14 7h1M9 11h1M14 11h1M9 15h1M14 15h1" /></>} />;
export const IconPhone = (p: { size?: number }) => <I {...p} d={<><rect x="7" y="2" width="10" height="20" rx="2" /><path d="M11 18h2" /></>} />;
export const IconPlay = (p: { size?: number }) => <I {...p} d={<path d="M7 4l13 8-13 8z" fill="currentColor" />} />;
export const IconPause = (p: { size?: number }) => <I {...p} d={<><path d="M8 4v16M16 4v16" strokeWidth={3} /></>} />;
export const IconFit = (p: { size?: number }) => <I {...p} d={<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />} />;
export const IconFlow = (p: { size?: number }) => <I {...p} d={<><path d="M3 12h4l3-6 4 12 3-6h4" /></>} />;
export const IconShield = (p: { size?: number }) => <I {...p} d={<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z" />} />;
export const IconFile = (p: { size?: number }) => <I {...p} d={<><path d="M6 2h9l5 5v15H6z" /><path d="M14 2v6h6M9 13h8M9 17h6" /></>} />;
export const IconSnow = (p: { size?: number }) => <I {...p} d={<path d="M12 2v20M4 7l16 10M20 7L4 17" />} />;
