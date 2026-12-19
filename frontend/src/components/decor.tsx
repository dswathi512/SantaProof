/**
 * Lightweight hand-drawn-style Christmas SVG decorations.
 *
 * All components are purely presentational (`aria-hidden`) and sized
 * via `className`/`width`/`height`. Palette follows the SantaProof
 * design tokens — pass `currentColor`-friendly defaults or explicit
 * fills through props where useful.
 */

import type { CSSProperties, HTMLAttributes, SVGProps } from 'react';

type DecorProps = SVGProps<SVGSVGElement> & { title?: string };

function Svg({
  children,
  className,
  title,
  ...rest
}: DecorProps) {
  return (
    <svg
      viewBox="0 0 64 64"
      className={className}
      role={title ? 'img' : undefined}
      aria-hidden={title ? undefined : true}
      aria-label={title}
      fill="none"
      {...rest}
    >
      {children}
    </svg>
  );
}

/** Six-armed snowflake. */
export function Snowflake({ className, ...rest }: DecorProps) {
  return (
    <Svg className={className} {...rest}>
      <g stroke="currentColor" strokeWidth="2.4" strokeLinecap="round">
        <path d="M32 6v52M9 19l46 26M55 19L9 45" />
        <path d="M32 6l-5 7m5-7 5 7M32 58l-5-7m5 7 5-7M9 19l8 2m-8-2 2 8M55 19l-8 2m8-2-2 8M9 45l8-2m-8 2 2-8M55 45l-8-2m8 2-2-8" />
      </g>
    </Svg>
  );
}

/** Hanging bauble ornament with string and cap. */
export function Bauble({
  className,
  body = '#B95C55',
  accent = '#D6A85D',
  ...rest
}: DecorProps & { body?: string; accent?: string }) {
  return (
    <Svg className={className} {...rest}>
      <path
        d="M32 4v10"
        stroke="#D6A85D"
        strokeWidth="2"
        strokeLinecap="round"
      />
      <rect x="26" y="12" width="12" height="7" rx="2" fill={accent} />
      <circle cx="32" cy="36" r="19" fill={body} />
      <path
        d="M32 17a19 19 0 0 1 0 38"
        fill="none"
        stroke={accent}
        strokeWidth="2"
        opacity="0.7"
      />
      <ellipse
        cx="25"
        cy="29"
        rx="5"
        ry="8"
        fill="#FFF8E9"
        opacity="0.55"
        transform="rotate(-20 25 29)"
      />
      <circle cx="32" cy="36" r="3.4" fill={accent} />
    </Svg>
  );
}

/** Small brass-style bell. */
export function Bell({ className, ...rest }: DecorProps) {
  return (
    <Svg className={className} {...rest}>
      <path
        d="M32 8c-10 0-16 8-16 18 0 9-3 13-6 16h44c-3-3-6-7-6-16 0-10-6-18-16-18Z"
        fill="#D6A85D"
      />
      <path
        d="M32 8c-4 0-7 1-10 3"
        stroke="#4A1119"
        strokeWidth="2.4"
        strokeLinecap="round"
      />
      <circle cx="32" cy="46" r="4.5" fill="#4A1119" />
      <rect x="29" y="4" width="6" height="6" rx="2" fill="#4A1119" />
      <path
        d="M18 30c4-4 8-6 14-6"
        stroke="#FFF8E9"
        strokeWidth="2.4"
        strokeLinecap="round"
        opacity="0.6"
      />
    </Svg>
  );
}

/** Layered Christmas tree with star topper. */
export function Tree({ className, ...rest }: DecorProps) {
  return (
    <Svg className={className} {...rest}>
      <path
        d="M32 4l3.4 7.4 8 .7-6 5.4 1.8 7.8L32 21.4l-7.2 3.9 1.8-7.8-6-5.4 8-.7L32 4Z"
        fill="#D6A85D"
      />
      <path
        d="M32 16 14 44h36L32 16Z"
        fill="#174B36"
        stroke="#103A2A"
        strokeWidth="1.6"
      />
      <path
        d="M32 27 19 50h26L32 27Z"
        fill="#1E5C42"
        stroke="#103A2A"
        strokeWidth="1.6"
      />
      <path
        d="M32 38 24 58h16L32 38Z"
        fill="#174B36"
        stroke="#103A2A"
        strokeWidth="1.6"
      />
      <rect x="27" y="58" width="10" height="5" rx="1.4" fill="#4A1119" />
      <circle cx="32" cy="34" r="2" fill="#B95C55" />
      <circle cx="24" cy="47" r="2" fill="#D6A85D" />
      <circle cx="40" cy="47" r="2" fill="#B95C55" />
      <circle cx="28" cy="55" r="2" fill="#D6A85D" />
      <circle cx="38" cy="55" r="2" fill="#B95C55" />
    </Svg>
  );
}

/** Wrapped gift box with ribbon and bow. */
export function GiftBox({
  className,
  wrap = '#651C24',
  ribbon = '#D6A85D',
  ...rest
}: DecorProps & { wrap?: string; ribbon?: string }) {
  return (
    <Svg className={className} {...rest}>
      <rect x="10" y="26" width="44" height="32" rx="3" fill={wrap} />
      <rect x="6" y="20" width="52" height="10" rx="3" fill={wrap} />
      <rect x="29" y="20" width="6" height="38" fill={ribbon} />
      <path
        d="M32 20c-6-8-14-6-13 0 1 4 7 4 13 0Zm0 0c6-8 14-6 13 0-1 4-7 4-13 0Z"
        fill={ribbon}
      />
      <circle cx="32" cy="20" r="3" fill={ribbon} />
      <path
        d="M14 30h36M14 44h36"
        stroke="#FFF8E9"
        strokeWidth="1.4"
        opacity="0.25"
      />
    </Svg>
  );
}

/** Decorative bow. */
export function Bow({ className, ...rest }: DecorProps) {
  return (
    <Svg className={className} {...rest}>
      <path
        d="M32 30C24 18 10 18 10 28c0 8 10 8 22 6Zm0 0c8-12 22-12 22-2 0 8-10 8-22 6Z"
        fill="#D6A85D"
      />
      <circle cx="32" cy="29" r="4.4" fill="#B95C55" />
      <path
        d="M30 34l-3 10m8-10 3 10"
        stroke="#D6A85D"
        strokeWidth="3"
        strokeLinecap="round"
      />
    </Svg>
  );
}

/** Holly sprig with berries. */
export function Holly({ className, ...rest }: DecorProps) {
  return (
    <Svg className={className} {...rest}>
      <path
        d="M32 58C22 44 14 36 12 24c10 2 18 8 20 20Zm0 0c10-14 18-22 20-34-10 2-18 8-20 20Z"
        fill="#174B36"
      />
      <path
        d="M32 58c-2-10 2-20 8-28"
        stroke="#103A2A"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <circle cx="26" cy="34" r="4" fill="#B95C55" />
      <circle cx="36" cy="28" r="4" fill="#B95C55" />
      <circle cx="32" cy="44" r="3.4" fill="#B95C55" />
    </Svg>
  );
}

/** Four-point sparkle / star. */
export function Sparkle({ className, ...rest }: DecorProps) {
  return (
    <Svg className={className} {...rest}>
      <path
        d="M32 8c2 12 8 18 20 20-12 2-18 8-20 20-2-12-8-18-20-20 12-2 18-8 20-20Z"
        fill="#D6A85D"
      />
    </Svg>
  );
}

/** Candy cane. */
export function CandyCane({ className, ...rest }: DecorProps) {
  return (
    <Svg className={className} {...rest}>
      <path
        d="M40 6v44a14 14 0 0 1-28 0"
        stroke="#B95C55"
        strokeWidth="9"
        strokeLinecap="round"
        fill="none"
      />
      <path
        d="M40 6v44a14 14 0 0 1-28 0"
        stroke="#FFF8E9"
        strokeWidth="9"
        strokeLinecap="round"
        strokeDasharray="7 9"
        fill="none"
        opacity="0.85"
      />
    </Svg>
  );
}

/** Small snowman. */
export function Snowman({ className, ...rest }: DecorProps) {
  return (
    <Svg className={className} {...rest}>
      <circle cx="32" cy="44" r="17" fill="#FFF8E9" />
      <circle cx="32" cy="21" r="11" fill="#FFF8E9" />
      <path
        d="M32 12l2.6 5.4 6 .7-4.5 4.1 1.2 5.8-5.3-3-5.3 3 1.2-5.8-4.5-4.1 6-.7L32 12Z"
        fill="#D6A85D"
      />
      <circle cx="28" cy="19" r="1.6" fill="#4A1119" />
      <circle cx="36" cy="19" r="1.6" fill="#4A1119" />
      <path
        d="M32 23l7 2-7 2Z"
        fill="#D6A85D"
      />
      <path
        d="M22 40c3-3 7-3 10 0m2-2c3-3 7-3 10 0"
        stroke="#4A1119"
        strokeWidth="1.6"
        strokeLinecap="round"
        fill="none"
      />
      <rect x="24" y="34" width="16" height="4" rx="2" fill="#174B36" />
    </Svg>
  );
}

/** Row of baubles hanging on strings — for top edges of dark sections. */
export function OrnamentRow({
  className,
  count = 7,
  ...rest
}: HTMLAttributes<HTMLDivElement> & { count?: number }) {
  const colors = ['#B95C55', '#D6A85D', '#FFF8E9', '#174B36'];
  const ornaments = Array.from({ length: count }, (_, i) => ({
    left: `${(i + 0.5) * (100 / count)}%`,
    delay: `${(i % 5) * 0.9}s`,
    color: colors[i % colors.length],
    flip: i % 2 === 0,
  }));
  return (
    <div
      className={className}
      aria-hidden="true"
      {...rest}
    >
      {ornaments.map((o, i) => (
        <span
          key={i}
          className="animate-swing absolute top-0"
          style={{
            left: o.left,
            transformOrigin: 'top center',
            animationDelay: o.delay,
          }}
        >
          <svg width="3" height="34" viewBox="0 0 3 34" aria-hidden="true">
            <line
              x1="1.5"
              y1="0"
              x2="1.5"
              y2="34"
              stroke="#D6A85D"
              strokeWidth="1"
              opacity="0.8"
            />
          </svg>
          <Bauble
            className={`block h-9 w-9 -translate-x-1/2 ${o.flip ? '-scale-x-100' : ''}`}
            body={o.color}
          />
        </span>
      ))}
    </div>
  );
}

/** Deterministic sprinkle of snowflakes for dark backgrounds. */
export function Snowfall({
  className,
  count = 18,
}: {
  className?: string;
  count?: number;
}) {
  const flakes = Array.from({ length: count }, (_, i) => {
    const seed = (i * 2654435761) % 1000 / 1000;
    const seed2 = (i * 40503 + 77) % 1000 / 1000;
    const seed3 = (i * 92821 + 13) % 1000 / 1000;
    return {
      left: `${(seed * 96 + 2).toFixed(1)}%`,
      size: 10 + seed2 * 16,
      duration: `${9 + seed3 * 10}s`,
      delay: `${-(seed * 20).toFixed(1)}s`,
      drift: `${(seed2 - 0.5) * 80}px`,
      opacity: 0.25 + seed3 * 0.4,
    };
  });
  return (
    <div className={className} aria-hidden="true">
      {flakes.map((f, i) => (
        <Snowflake
          key={i}
          className="animate-snow absolute top-0 text-ivory"
          style={
            {
              left: f.left,
              width: f.size,
              height: f.size,
              animationDuration: f.duration,
              animationDelay: f.delay,
              '--snow-drift': f.drift,
              '--snow-opacity': f.opacity,
            } as CSSProperties
          }
        />
      ))}
    </div>
  );
}

/** Simple padlock for the privacy section. */
export function Padlock({ className, ...rest }: DecorProps) {
  return (
    <Svg className={className} {...rest}>
      <rect x="16" y="30" width="32" height="26" rx="5" fill="#D6A85D" />
      <path
        d="M24 30v-8a8 8 0 0 1 16 0v8"
        stroke="#F5EBD5"
        strokeWidth="5"
        fill="none"
      />
      <circle cx="32" cy="41" r="4" fill="#4A1119" />
      <rect x="30.4" y="43" width="3.2" height="8" rx="1.6" fill="#4A1119" />
    </Svg>
  );
}
