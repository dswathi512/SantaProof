export default function LandingPage() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-red-950 px-6 text-center text-white">
      <h1 className="text-5xl font-bold tracking-tight sm:text-6xl">
        SantaProof
      </h1>
      <p className="mt-4 max-w-xl text-lg text-red-200">
        A privacy-preserving Secret Santa. Organize exchanges, share wishlists,
        and recover gracefully when plans change — without exposing who is
        buying for whom.
      </p>
      <p className="mt-8 text-sm text-red-300">
        Hackathon build — work in progress.
      </p>
    </main>
  );
}
