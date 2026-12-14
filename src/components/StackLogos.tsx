import { useState } from 'react';
import type { StackKey } from '../data/beehiveSiteData';

const LOGO_ASSETS: Record<
  StackKey,
  { src: string; alt: string; frameClass: string; imgClass: string }
> = {
  smol: {
    src: '/logos/smol.svg',
    alt: 'smol machines logo',
    frameClass: 'w-6 h-6 rounded-[5px] overflow-hidden flex items-center justify-center shrink-0',
    imgClass: 'w-full h-full object-contain',
  },
  notte: {
    src: '/logos/notte.png',
    alt: 'Notte logo',
    frameClass: 'w-6 h-6 flex items-center justify-center shrink-0',
    imgClass: 'w-[22px] h-[22px] object-contain',
  },
  photon: {
    src: '/logos/photon.png',
    alt: 'Photon logo',
    frameClass: 'w-6 h-6 flex items-center justify-center shrink-0',
    imgClass: 'w-[21px] h-[21px] object-contain',
  },
  primitive: {
    src: '/logos/primitive.png',
    alt: 'Primitive logo',
    frameClass: 'w-6 h-6 flex items-center justify-center shrink-0',
    imgClass: 'w-[23px] h-[23px] object-contain',
  },
  python: {
    src: '/logos/python.svg',
    alt: 'Python logo',
    frameClass: 'w-6 h-6 flex items-center justify-center shrink-0',
    imgClass: 'w-[21px] h-[21px] object-contain',
  },
};

export function StackLogo({ kind }: { kind: StackKey }) {
  const [failed, setFailed] = useState(false);
  const asset = LOGO_ASSETS[kind];

  if (failed) {
    return (
      <span
        aria-hidden="true"
        className="w-6 h-6 rounded-[5px] bg-[#2a2a2a] text-[#F5C518] text-[11px] font-semibold inline-flex items-center justify-center uppercase shrink-0"
      >
        {kind.slice(0, 2)}
      </span>
    );
  }

  return (
    <span className={asset.frameClass}>
      <img
        src={asset.src}
        alt={asset.alt}
        width={24}
        height={24}
        loading="lazy"
        decoding="async"
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
        className={asset.imgClass}
      />
    </span>
  );
}
