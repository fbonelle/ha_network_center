/**
 * How a measured card or screen is compared with its visual reference.
 *
 * Linux is the reference platform: it is the one the continuous integration runs, so every
 * fixture has a Linux reference and a fixture without one fails there. On another platform
 * (a contributor's macOS, say) fonts and antialiasing differ: the references that platform has
 * are still compared, and a fixture it has none for is counted and named, never a failure.
 */
export const REFERENCE_PLATFORM = "linux";

/** The largest differences fonts and antialiasing make between two Chrome hosts. */
const HEIGHT_TOLERANCE = 24;
const COLOUR_TOLERANCE = 9;

/**
 * Compare one signature with its reference on a platform. `issues` names each difference
 * (its height, its colours), or the missing reference on the reference platform;
 * `unreferenced` says that another platform has no reference for it, which is no issue.
 */
export function compareSignature(fixture, signature, expected, platform) {
  if (!expected || expected.rgb.length !== signature.rgb.length) {
    return platform === REFERENCE_PLATFORM
      ? { issues: [`Missing ${platform} visual baseline for ${fixture}`], unreferenced: false }
      : { issues: [], unreferenced: true };
  }
  const issues = [];
  if (Math.abs(signature.height - expected.height) > HEIGHT_TOLERANCE) {
    issues.push(`${fixture} card height changed from ${expected.height}px to ${signature.height}px`);
  }
  const difference = signature.rgb.reduce((sum, value, index) => sum + Math.abs(value - expected.rgb[index]), 0);
  const meanDifference = difference / signature.rgb.length;
  if (meanDifference > COLOUR_TOLERANCE) issues.push(`${fixture} differs from its visual baseline by ${meanDifference.toFixed(2)}`);
  return { issues, unreferenced: false };
}
