/** Map Amplify/Cognito error names to user-friendly copy. */
export function authErrorMessage(err: unknown): string {
  const name = err instanceof Error ? err.name : '';
  switch (name) {
    case 'NotAuthorizedException':
      return 'Incorrect email or password.';
    case 'UserNotFoundException':
      return 'No account found for that email.';
    case 'UserNotConfirmedException':
      return 'Please confirm your email before signing in.';
    case 'UsernameExistsException':
      return 'An account with that email already exists.';
    case 'InvalidPasswordException':
      return 'Password does not meet the requirements.';
    case 'CodeMismatchException':
      return 'That code is incorrect — check the email and try again.';
    case 'ExpiredCodeException':
      return 'That code has expired — request a new one.';
    case 'LimitExceededException':
      return 'Too many attempts — please wait a little and try again.';
    case 'AuthNotConfiguredError':
      return 'Authentication is not configured yet.';
    default:
      return err instanceof Error && err.message
        ? err.message
        : 'Something went wrong — please try again.';
  }
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function isValidEmail(value: string): boolean {
  return EMAIL_RE.test(value.trim());
}

/** Cognito's default minimum password length. */
export const MIN_PASSWORD_LENGTH = 8;
