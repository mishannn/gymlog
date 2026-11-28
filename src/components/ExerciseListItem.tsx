import { useState, type ReactNode } from 'react';
import { Dumbbell } from 'lucide-react';
import type { Exercise } from '../lib/types';
import { exerciseDisplayName, exerciseMeta, mediaUrl } from '../lib/labels';
import { cn } from '../lib/utils';

interface ExerciseListItemProps {
  exercise: Exercise;
  onClick?: () => void;
  trailing?: ReactNode;
}

interface ExerciseThumbProps {
  exercise: Pick<Exercise, 'imagePath'>;
  className?: string;
  iconSize?: number;
}

export function ExerciseThumb({ exercise, className, iconSize = 20 }: ExerciseThumbProps) {
  const [imageBroken, setImageBroken] = useState(false);
  const image = mediaUrl(exercise.imagePath);

  return (
    <span
      className={cn(
        'grid h-14 w-14 shrink-0 place-items-center overflow-hidden rounded-xl border border-line bg-panel-2',
        className,
      )}
    >
      {image && !imageBroken ? (
        <img
          src={image}
          alt=""
          loading="lazy"
          className="h-full w-full object-cover"
          onError={() => setImageBroken(true)}
        />
      ) : (
        <Dumbbell size={iconSize} className="text-quiet" />
      )}
    </span>
  );
}

export function ExerciseListItem({ exercise, onClick, trailing }: ExerciseListItemProps) {
  return (
    <div className="flex items-center gap-2">
      <button
        type="button"
        onClick={onClick}
        className="flex min-w-0 flex-1 items-center gap-3 rounded-xl px-1 py-1.5 text-left transition-colors hover:bg-ink/[0.03] active:bg-ink/5"
      >
        <ExerciseThumb exercise={exercise} />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[15px] font-semibold text-ink">
            {exerciseDisplayName(exercise)}
          </span>
          <span className="mt-0.5 block truncate text-xs text-quiet">{exerciseMeta(exercise)}</span>
        </span>
      </button>
      {trailing ? <div className="shrink-0">{trailing}</div> : null}
    </div>
  );
}
