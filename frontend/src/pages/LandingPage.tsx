import { Link } from 'react-router-dom';

import {
  Bauble,
  Bell,
  Bow,
  CandyCane,
  FeatureCard,
  GiftBox,
  Holly,
  OrnamentRow,
  Padlock,
  Snowfall,
  Snowflake,
  Snowman,
  Sparkle,
  Tree,
  buttonClass,
} from '../components';
import { Eyebrow } from '../components/ui';

/** Arched "Christmas scene" frame for the hero — pure SVG/CSS art. */
function HeroScene() {
  return (
    <div className="frame-double mx-auto w-full max-w-md overflow-hidden rounded-t-[999px] rounded-b-3xl">
      <div className="frame-inner relative overflow-hidden rounded-t-[999px] rounded-b-3xl bg-gradient-to-b from-[#5c1a22] via-burgundy to-burgundy-dark">
        {/* sky sparkles */}
        <Sparkle className="animate-twinkle absolute left-[16%] top-[12%] h-5 w-5 text-gold" />
        <Sparkle
          className="animate-twinkle absolute right-[18%] top-[20%] h-4 w-4 text-ivory"
          style={{ animationDelay: '1.2s' }}
        />
        <Sparkle
          className="animate-twinkle absolute left-[30%] top-[8%] h-3.5 w-3.5 text-gold"
          style={{ animationDelay: '2.1s' }}
        />
        {/* snowy ground */}
        <div className="absolute inset-x-0 bottom-0 h-16 rounded-t-[50%] bg-ivory/95" />
        {/* tree */}
        <Tree className="absolute bottom-10 left-1/2 h-44 w-44 -translate-x-1/2 drop-shadow-lg" />
        {/* gifts at the tree base */}
        <GiftBox className="absolute bottom-8 left-[16%] h-14 w-14" />
        <GiftBox
          className="absolute bottom-9 right-[15%] h-12 w-12"
          wrap="#174B36"
        />
        <GiftBox
          className="absolute bottom-7 left-[30%] h-9 w-9"
          wrap="#B95C55"
          ribbon="#FFF8E9"
        />
        {/* snowman corner */}
        <Snowman className="absolute bottom-6 right-[6%] h-16 w-16" />
        {/* falling snow inside the frame */}
        <Snowfall className="absolute inset-0" count={10} />
        {/* caption ribbon */}
        <div className="absolute inset-x-6 bottom-2 flex items-center justify-center gap-2 rounded-full bg-ivory/90 px-4 py-1.5 shadow-card">
          <Bow className="h-5 w-5" />
          <span className="font-display text-sm font-semibold text-burgundy">
            Season&apos;s greetings
          </span>
          <Bow className="h-5 w-5 -scale-x-100" />
        </div>
      </div>
    </div>
  );
}

const STEPS = [
  {
    icon: GiftBox,
    title: 'Create your exchange',
    body: 'Set a name, budget, date and participation mode in a few minutes.',
  },
  {
    icon: Bell,
    title: 'Invite your friends',
    body: 'Share your exchange and let everyone join when they are ready.',
  },
  {
    icon: Sparkle,
    title: 'Discover your secret recipient',
    body: 'When the draw runs, your assignment appears — only yours.',
  },
  {
    icon: CandyCane,
    title: 'Make someone’s Christmas special',
    body: 'Shop their wishlist and give a gift they will actually love.',
  },
];

const FEATURES = [
  {
    icon: Padlock,
    title: 'Secret by design',
    body: 'Assignments are encrypted and visible only to the person buying the gift — never the organizer.',
  },
  {
    icon: GiftBox,
    title: 'Wishlists that matter',
    body: 'Participants share the gifts they actually want, with links and priorities.',
  },
  {
    icon: Holly,
    title: 'Graceful recovery',
    body: 'If plans change, SantaProof redraws fairly and keeps every secret safe.',
  },
];

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-cream">
      {/* ---------------- Navigation ---------------- */}
      <header className="sticky top-0 z-40 border-b border-gold/30 bg-burgundy shadow-card">
        <nav
          className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3 sm:px-6"
          aria-label="Main"
        >
          <a
            href="#top"
            className="flex items-center gap-2.5 font-display text-xl font-semibold text-ivory"
          >
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-ivory/15 ring-1 ring-gold/60">
              <GiftBox className="h-6 w-6" wrap="#FFF8E9" ribbon="#D6A85D" />
            </span>
            SantaProof
          </a>
          <div className="hidden items-center gap-6 md:flex">
            <a
              href="#how-it-works"
              className="font-body text-sm font-bold text-cream/90 transition-colors hover:text-gold"
            >
              How It Works
            </a>
            <a
              href="#features"
              className="font-body text-sm font-bold text-cream/90 transition-colors hover:text-gold"
            >
              Features
            </a>
            <a
              href="#privacy"
              className="font-body text-sm font-bold text-cream/90 transition-colors hover:text-gold"
            >
              Privacy
            </a>
          </div>
          <div className="flex items-center gap-2.5">
            <Link to="/sign-in" className={buttonClass('ghost', 'hidden px-4 py-2 sm:inline-flex')}>
              Sign In
            </Link>
            <Link to="/sign-up" className={buttonClass('cream', 'px-4 py-2')}>
              Create an Exchange
            </Link>
          </div>
        </nav>
        {/* Compact mobile nav — section anchors hidden from the main row */}
        <nav
          className="flex items-center justify-center gap-6 border-t border-cream/10 py-2 md:hidden"
          aria-label="Page sections"
        >
          {[
            { label: 'How It Works', href: '#how-it-works' },
            { label: 'Features', href: '#features' },
            { label: 'Privacy', href: '#privacy' },
          ].map(({ label, href }) => (
            <a
              key={label}
              href={href}
              className="font-body text-xs font-bold text-cream/90"
            >
              {label}
            </a>
          ))}
        </nav>
      </header>

      {/* ---------------- Hero ---------------- */}
      <section
        id="top"
        className="relative overflow-hidden bg-burgundy text-cream"
      >
        <OrnamentRow className="pointer-events-none absolute inset-x-0 top-0 h-16" count={9} />
        <Snowfall className="pointer-events-none absolute inset-0" count={22} />
        <Tree className="pointer-events-none absolute -bottom-4 -left-10 h-56 w-56 text-forest opacity-90" />
        <Tree className="pointer-events-none absolute -bottom-4 -right-10 h-56 w-56 -scale-x-100 text-forest opacity-90" />
        <Bauble className="pointer-events-none absolute right-[8%] top-24 hidden h-10 w-10 lg:block" />
        <Snowflake className="pointer-events-none absolute left-[6%] top-28 hidden h-8 w-8 text-gold/70 lg:block" />

        <div className="relative mx-auto grid max-w-6xl gap-12 px-4 pb-24 pt-16 sm:px-6 lg:grid-cols-2 lg:items-center lg:pb-28 lg:pt-24">
          <div>
            <Eyebrow className="text-gold">Secret Santa, perfected</Eyebrow>
            <h1 className="mt-3 font-display text-4xl font-semibold leading-tight text-ivory sm:text-5xl lg:text-6xl">
              Make Christmas a little more{' '}
              <span className="text-gold">magical</span>.
            </h1>
            <p className="mt-5 max-w-lg font-body text-lg leading-relaxed text-cream/90">
              Bring everyone together for a Secret Santa experience full of
              surprises, thoughtful gifts and memories worth keeping.
            </p>
            <div className="mt-8 flex flex-col gap-3 sm:flex-row">
              <Link to="/sign-up" className={buttonClass('cream', 'px-7 py-3 text-base')}>
                Create an Exchange
              </Link>
              <Link to="/sign-in" className={buttonClass('ghost', 'px-7 py-3 text-base')}>
                Join an Exchange
              </Link>
            </div>
            <p className="mt-6 flex items-center gap-2 font-body text-sm text-cream/80">
              <Padlock className="h-5 w-5 shrink-0 text-gold" />
              Your assignments stay secret. Even from the organizer.
            </p>
          </div>
          <HeroScene />
        </div>
      </section>

      {/* ---------------- How it works ---------------- */}
      <section id="how-it-works" className="bg-cream py-20">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <div className="mx-auto max-w-2xl text-center">
            <Eyebrow>How it works</Eyebrow>
            <h2 className="mt-2 font-display text-3xl font-semibold text-burgundy sm:text-4xl">
              Four little steps to a merrier Christmas
            </h2>
            <p className="mt-3 font-body text-lg text-burgundy-deep/70">
              No spreadsheets, no awkward guessing — just a fair draw and a
              whole lot of cheer.
            </p>
          </div>
          <ol className="mt-12 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
            {STEPS.map((step, i) => (
              <li key={step.title}>
                <div className="group h-full rounded-2xl border border-cream bg-ivory p-6 shadow-card transition-all duration-200 hover:-translate-y-1 hover:shadow-lift">
                  <div className="flex items-center gap-3">
                    <span className="grid h-12 w-12 place-items-center rounded-xl bg-burgundy text-ivory shadow-card">
                      <step.icon className="h-7 w-7" />
                    </span>
                    <span className="font-display text-sm font-semibold text-gold">
                      Step {i + 1}
                    </span>
                  </div>
                  <h3 className="mt-4 font-display text-xl font-semibold text-burgundy">
                    {step.title}
                  </h3>
                  <p className="mt-2 font-body text-sm leading-relaxed text-burgundy-deep/75">
                    {step.body}
                  </p>
                </div>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* ---------------- Features ---------------- */}
      <section id="features" className="border-y border-gold/30 bg-ivory py-20">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <div className="mx-auto max-w-2xl text-center">
            <Eyebrow>Why SantaProof</Eyebrow>
            <h2 className="mt-2 font-display text-3xl font-semibold text-burgundy sm:text-4xl">
              Thoughtful giving, minus the guesswork
            </h2>
          </div>
          <div className="mt-12 grid gap-8 md:grid-cols-3">
            {FEATURES.map((f) => (
              <FeatureCard key={f.title}>
                <f.icon className="h-10 w-10 text-gold" />
                <h3 className="mt-4 font-display text-2xl font-semibold">
                  {f.title}
                </h3>
                <p className="mt-2 font-body text-sm leading-relaxed text-cream/85">
                  {f.body}
                </p>
              </FeatureCard>
            ))}
          </div>
        </div>
      </section>

      {/* ---------------- Privacy ---------------- */}
      <section id="privacy" className="relative overflow-hidden bg-forest py-20 text-ivory">
        <OrnamentRow className="pointer-events-none absolute inset-x-0 top-0 h-14" count={8} />
        <Snowfall className="pointer-events-none absolute inset-0" count={14} />
        <Holly className="pointer-events-none absolute -left-6 top-16 h-28 w-28 opacity-60" />
        <Holly className="pointer-events-none absolute -right-6 bottom-10 h-28 w-28 -scale-x-100 opacity-60" />
        <div className="relative mx-auto grid max-w-5xl items-center gap-10 px-4 sm:px-6 lg:grid-cols-[1fr_auto]">
          <div>
            <Eyebrow className="text-gold">Privacy, promised</Eyebrow>
            <h2 className="mt-2 font-display text-3xl font-semibold sm:text-4xl">
              Some secrets are worth keeping.
            </h2>
            <ul className="mt-6 space-y-4 font-body text-lg text-ivory/90">
              <li className="flex items-start gap-3">
                <Padlock className="mt-1 h-6 w-6 shrink-0 text-gold" />
                Organizers manage the exchange without ever seeing the
                assignments.
              </li>
              <li className="flex items-start gap-3">
                <GiftBox className="mt-1 h-6 w-6 shrink-0 text-gold" wrap="#FFF8E9" ribbon="#D6A85D" />
                Participants only ever see their own recipient — no full
                mapping exists to leak.
              </li>
              <li className="flex items-start gap-3">
                <Snowflake className="mt-1 h-6 w-6 shrink-0 text-gold" />
                Assignment details stay encrypted at rest, end to end.
              </li>
            </ul>
          </div>
          <div className="frame-double hidden rounded-2xl bg-forest-deep p-8 sm:block">
            <div className="frame-inner grid h-44 w-44 place-items-center rounded-xl bg-forest">
              <GiftBox className="h-24 w-24" wrap="#FFF8E9" ribbon="#D6A85D" />
            </div>
          </div>
        </div>
      </section>

      {/* ---------------- Final CTA ---------------- */}
      <section className="bg-burgundy-dark py-20 text-center">
        <div className="mx-auto max-w-3xl px-4 sm:px-6">
          <div className="frame-double rounded-3xl bg-burgundy">
            <div className="frame-inner rounded-2xl px-6 py-14 sm:px-12">
              <Snowflake className="mx-auto h-8 w-8 text-gold" />
              <h2 className="mt-4 font-display text-3xl font-semibold text-ivory sm:text-4xl">
                Ready to make someone&apos;s Christmas?
              </h2>
              <p className="mx-auto mt-3 max-w-md font-body text-lg text-cream/85">
                Set up your exchange today — the surprises start now.
              </p>
              <Link to="/sign-up" className={buttonClass('cream', 'mt-8 px-8 py-3.5 text-base')}>
                Start Your Secret Santa
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* ---------------- Footer ---------------- */}
      <footer className="border-t border-gold/20 bg-burgundy-dark pb-10 pt-12 text-cream">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <div className="flex flex-col items-center gap-8 md:flex-row md:items-start md:justify-between">
            <div className="text-center md:text-left">
              <p className="flex items-center justify-center gap-2 font-display text-xl font-semibold text-ivory md:justify-start">
                <GiftBox className="h-6 w-6" wrap="#FFF8E9" ribbon="#D6A85D" />
                SantaProof
              </p>
              <p className="mt-2 max-w-xs font-body text-sm text-cream/70">
                Privacy-preserving Secret Santa for people who like their
                surprises — and their secrets — kept.
              </p>
            </div>
            <nav aria-label="Footer" className="flex flex-wrap justify-center gap-x-8 gap-y-3">
              {[
                { label: 'How It Works', href: '#how-it-works' },
                { label: 'Features', href: '#features' },
                { label: 'Privacy', href: '#privacy' },
              ].map(({ label, href }) => (
                <a
                  key={label}
                  href={href}
                  className="font-body text-sm font-bold text-cream/80 transition-colors hover:text-gold"
                >
                  {label}
                </a>
              ))}
            </nav>
          </div>
          <div className="mt-10 flex flex-col items-center justify-between gap-3 border-t border-cream/10 pt-6 sm:flex-row">
            <p className="font-body text-xs text-cream/60">
              © {new Date().getFullYear()} SantaProof. Made with care and a
              little magic.
            </p>
            <Bauble className="h-7 w-7" body="#B95C55" accent="#D6A85D" />
          </div>
        </div>
      </footer>
    </div>
  );
}
