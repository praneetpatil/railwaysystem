import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import type { ApiError } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { notify } from '@/components/ui/Toast';
import { AuthLayout } from './AuthLayout';
import { loginSchema, safeNext, type LoginValues } from './schemas';
import { useAuth } from './useAuth';

export function LoginPage() {
  const { login, status } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get('next'));
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<LoginValues>({ resolver: zodResolver(loginSchema), mode: 'onBlur' });

  if (status === 'authenticated') return <Navigate to={next} replace />;

  const onSubmit = handleSubmit(async (values) => {
    try {
      await login(values.email, values.password);
      notify.success('Welcome back!');
      navigate(next, { replace: true });
    } catch (err) {
      const e = err as ApiError;
      const message =
        e.status === 401
          ? 'Incorrect email or password.'
          : e.status === 429
            ? 'Too many attempts. Please wait a minute and try again.'
            : e.message;
      setError('root', { message });
      notify.error(message);
    }
  });

  return (
    <AuthLayout title="Log in" subtitle="Welcome back to RailSeat.">
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
        <Input
          label="Email"
          type="email"
          autoComplete="email"
          required
          error={errors.email?.message}
          {...register('email')}
        />
        <Input
          label="Password"
          type="password"
          autoComplete="current-password"
          required
          error={errors.password?.message}
          {...register('password')}
        />
        {errors.root?.message && (
          <p role="alert" className="text-small text-danger">
            {errors.root.message}
          </p>
        )}
        <Button type="submit" size="lg" loading={isSubmitting}>
          Log in
        </Button>
      </form>
      <p className="mt-6 text-center text-small text-text-muted">
        New here?{' '}
        <Link
          to={`/register${params.get('next') ? `?next=${encodeURIComponent(next)}` : ''}`}
          className="font-medium text-primary underline"
        >
          Create an account
        </Link>
      </p>
    </AuthLayout>
  );
}
