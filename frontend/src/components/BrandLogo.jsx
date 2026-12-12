import React from 'react';

/**
 * BrandLogo
 * Crisp vector clinical-interoperability crest that renders natively on both
 * dark chrome (Topbar, dark Login) and light surfaces without an opaque raster box.
 */
const BrandLogo = ({ size = 'md', className = '' }) => {
  const dims = {
    sm: 'w-8 h-8 rounded-lg',
    md: 'w-9 h-9 rounded-xl',
    lg: 'w-14 h-14 rounded-2xl',
  };

  return (
    <div
      className={`inline-flex items-center justify-center flex-shrink-0 bg-gradient-to-br from-teal-500 via-teal-600 to-cyan-700 text-white ring-1 ring-teal-400/35 shadow-sm shadow-teal-950/30 ${
        dims[size] || dims.md
      } ${className}`}
      aria-hidden="true"
    >
      <svg
        viewBox="0 0 40 40"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="w-[68%] h-[68%]"
      >
        {/* Outer connected facility / clinic ring arcs */}
        <path
          d="M11.5 12.5C14.2 9.4 18.4 8 22.8 8.7C27.2 9.4 30.8 12.7 31.8 17.1"
          stroke="currentColor"
          strokeWidth="2.4"
          strokeLinecap="round"
          strokeOpacity="0.9"
        />
        <path
          d="M28.5 27.5C25.8 30.6 21.6 32 17.2 31.3C12.8 30.6 9.2 27.3 8.2 22.9"
          stroke="currentColor"
          strokeWidth="2.4"
          strokeLinecap="round"
          strokeOpacity="0.9"
        />
        {/* Bidirectional sync heartbeat wave */}
        <path
          d="M9 20H14.2L17.2 13.8L22.3 26.2L25.4 20H31"
          stroke="#ffffff"
          strokeWidth="2.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        {/* Maternal / Neonatal endpoint nodes */}
        <circle cx="9.5" cy="20" r="2.3" fill="#99f6e4" />
        <circle cx="30.5" cy="20" r="2.3" fill="#99f6e4" />
      </svg>
    </div>
  );
};

export default BrandLogo;
