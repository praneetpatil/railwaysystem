import { zodResolver } from '@hookform/resolvers/zod';
import { useForm, type Path } from 'react-hook-form';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import type { ApiError } from '@/api/errors';
import type { RegisterInput } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { DatePicker } from '@/components/ui/DatePicker';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { notify } from '@/components/ui/Toast';
import { AuthLayout } from './AuthLayout';
import { GENDERS, ID_PROOF_TYPES, registerSchema, safeNext, type RegisterValues } from './schemas';
import { useAuth } from './useAuth';

const ID_LABELS: Record<(typeof ID_PROOF_TYPES)[number], string> = {
  AADHAAR: 'Aadhaar',
  PAN: 'PAN',
  PASSPORT: 'Passport',
  VOTER_ID: 'Voter ID',
  DL: 'Driving licence',
};

/** Form values -> API body (empty optional fields are left out). */
export function toRegisterInput(v: RegisterValues): RegisterInput {
  const body: RegisterInput = {
    email: v.email.trim().toLowerCase(),
    password: v.password,
    full_name: v.full_name.trim(),
    mobile: v.mobile,
    gender: v.gender,
  };
  if (v.date_of_birth) body.date_of_birth = v.date_of_birth;
  if (v.id_proof_type && v.id_proof_no) {
    body.id_proof_type = v.id_proof_type;
    body.id_proof_no = v.id_proof_no.toUpperCase().replace(/\s/g, '');
  }
  return body;
}

export function RegisterPage() {
  const { register: signUp, status } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get('next'));
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<RegisterValues>({
    resolver: zodResolver(registerSchema),
    mode: 'onBlur',
    defaultValues: { gender: undefined, id_proof_type: '' },
  });

  if (status === 'authenticated') return <Navigate to={next} replace />;

  const onSubmit = handleSubmit(async (values) => {
    try {
      await signUp(toRegisterInput(values));
      notify.success('Account created. Welcome to RailSeat!');
      navigate(next, { replace: true });
    } catch (err) {
      const e = err as ApiError;
      const known: (keyof RegisterValues)[] = [
        'email',
        'password',
        'full_name',
        'mobile',
        'gender',
        'date_of_birth',
        'id_proof_type',
        'id_proof_no',
      ];
      let mapped = false;
      for (const [field, messages] of Object.entries(e.fieldErrors)) {
        if ((known as string[]).includes(field)) {
          setError(field as Path<RegisterValues>, { message: messages.join(' ') });
          mapped = true;
        }
      }
      if (!mapped) setError('root', { message: e.message });
      notify.error(mapped ? 'Please fix the highlighted fields.' : e.message);
    }
  });

  return (
    <AuthLayout title="Create your account" subtitle="Book trains in a few taps.">
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
        <Input
          label="Full name"
          autoComplete="name"
          required
          error={errors.full_name?.message}
          {...register('full_name')}
        />
        <Input
          label="Email"
          type="email"
          autoComplete="email"
          required
          error={errors.email?.message}
          {...register('email')}
        />
        <Input
          label="Mobile number"
          type="tel"
          inputMode="numeric"
          autoComplete="tel-national"
          required
          hint="10 digits, starting with 6-9"
          error={errors.mobile?.message}
          {...register('mobile')}
        />
        <Input
          label="Password"
          type="password"
          autoComplete="new-password"
          required
          hint="At least 8 characters with a letter and a digit"
          error={errors.password?.message}
          {...register('password')}
        />
        <Select
          label="Gender"
          required
          placeholder="Choose"
          defaultValue=""
          options={GENDERS.map((g) => ({ value: g.value, label: g.label }))}
          error={errors.gender?.message}
          {...register('gender')}
        />
        <DatePicker
          label="Date of birth (optional)"
          maxDaysAhead={0}
          error={errors.date_of_birth?.message}
          {...register('date_of_birth')}
        />
        <fieldset className="flex flex-col gap-4 rounded-md border border-border p-4">
          <legend className="px-1 text-small font-medium">ID proof (optional)</legend>
          <Select
            label="ID type"
            options={[
              { value: '', label: 'None' },
              ...ID_PROOF_TYPES.map((t) => ({ value: t, label: ID_LABELS[t] })),
            ]}
            error={errors.id_proof_type?.message}
            {...register('id_proof_type')}
          />
          <Input
            label="ID number"
            autoCapitalize="characters"
            error={errors.id_proof_no?.message}
            {...register('id_proof_no')}
          />
        </fieldset>
        {errors.root?.message && (
          <p role="alert" className="text-small text-danger">
            {errors.root.message}
          </p>
        )}
        <Button type="submit" size="lg" loading={isSubmitting}>
          Create account
        </Button>
      </form>
      <p className="mt-6 text-center text-small text-text-muted">
        Already registered?{' '}
        <Link to="/login" className="font-medium text-primary underline">
          Log in
        </Link>
      </p>
    </AuthLayout>
  );
}
