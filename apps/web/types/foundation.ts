/** Compile-time marker proving that strict frontend validation is active. */
export type FoundationStatus = Readonly<{
  phase: "repository-foundation";
  ready: true;
}>;
