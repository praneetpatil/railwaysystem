import { z } from 'zod';

/** Validation mirrors the backend rules (apps/accounts), so errors show before the request. */
export const MOBILE_RE = /^[6-9][0-9]{9}$/;

export const ID_PROOF_TYPES = ['AADHAAR', 'PAN', 'PASSPORT', 'VOTER_ID', 'DL'] as const;
export type IdProofType = (typeof ID_PROOF_TYPES)[number];

export const ID_PATTERNS: Record<IdProofType, { re: RegExp; hint: string }> = {
  AADHAAR: { re: /^[0-9]{12}$/, hint: 'Aadhaar is 12 digits' },
  PAN: { re: /^[A-Z]{5}[0-9]{4}[A-Z]$/, hint: 'PAN looks like ABCDE1234F' },
  PASSPORT: { re: /^[A-Z][0-9]{7}$/, hint: 'Passport looks like A1234567' },
  VOTER_ID: { re: /^[A-Z0-9]{6,20}$/, hint: 'Voter ID is 6-20 letters or digits' },
  DL: { re: /^[A-Z0-9]{6,20}$/, hint: 'Licence number is 6-20 letters or digits' },
};

export const GENDERS = [
  { value: 'M', label: 'Male' },
  { value: 'F', label: 'Female' },
  { value: 'T', label: 'Transgender' },
] as const;

const email = z.string().trim().min(1, 'Enter your email').email('Enter a valid email address');

export const passwordRule = z
  .string()
  .min(8, 'Use at least 8 characters')
  .regex(/[A-Za-z]/, 'Include at least one letter')
  .regex(/[0-9]/, 'Include at least one digit');

const mobile = z.string().regex(MOBILE_RE, 'Enter a 10-digit mobile number starting with 6-9');
const fullName = z
  .string()
  .trim()
  .min(2, 'Enter your full name')
  .max(100, 'At most 100 characters');
const gender = z.enum(['M', 'F', 'T'], { errorMap: () => ({ message: 'Choose a gender' }) });

const optionalIdProof = {
  date_of_birth: z.string().optional(),
  id_proof_type: z.union([z.enum(ID_PROOF_TYPES), z.literal('')]).optional(),
  id_proof_no: z.string().trim().optional(),
};

function checkIdProof(
  v: { id_proof_type?: string | undefined; id_proof_no?: string | undefined },
  ctx: z.RefinementCtx,
  requireType: boolean,
) {
  const type = v.id_proof_type || '';
  const no = (v.id_proof_no || '').toUpperCase().replace(/\s/g, '');
  if (!type && !no) return;
  if (!type && requireType) {
    ctx.addIssue({ code: 'custom', path: ['id_proof_type'], message: 'Choose the ID type' });
    return;
  }
  if (type && !no) {
    if (requireType)
      ctx.addIssue({ code: 'custom', path: ['id_proof_no'], message: 'Enter the ID number' });
    return;
  }
  const rule = ID_PATTERNS[type as IdProofType];
  if (rule && !rule.re.test(no)) {
    ctx.addIssue({ code: 'custom', path: ['id_proof_no'], message: rule.hint });
  }
}

export const loginSchema = z.object({
  email,
  password: z.string().min(1, 'Enter your password'),
});
export type LoginValues = z.infer<typeof loginSchema>;

export const registerSchema = z
  .object({
    email,
    password: passwordRule,
    full_name: fullName,
    mobile,
    gender,
    ...optionalIdProof,
  })
  .superRefine((v, ctx) => checkIdProof(v, ctx, true));
export type RegisterValues = z.infer<typeof registerSchema>;

export const profileSchema = z
  .object({ full_name: fullName, mobile, gender, ...optionalIdProof })
  .superRefine((v, ctx) => checkIdProof(v, ctx, false));
export type ProfileValues = z.infer<typeof profileSchema>;

export const changePasswordSchema = z
  .object({
    old_password: z.string().min(1, 'Enter your current password'),
    new_password: passwordRule,
    confirm: z.string().min(1, 'Repeat the new password'),
  })
  .superRefine((v, ctx) => {
    if (v.confirm && v.new_password !== v.confirm) {
      ctx.addIssue({ code: 'custom', path: ['confirm'], message: 'Passwords do not match' });
    }
  });
export type ChangePasswordValues = z.infer<typeof changePasswordSchema>;

/** Only follow ``next`` redirects that stay inside the app. */
export function safeNext(raw: string | null): string {
  return raw && raw.startsWith('/') && !raw.startsWith('//') && !raw.startsWith('/\\') ? raw : '/';
}
