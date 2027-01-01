import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import FormGroup from '@mui/material/FormGroup';

export interface ChoosablePerson {
  id: number;
  display_name: string;
}

interface PeopleChoiceProps {
  /** What the group of checkboxes is for. */
  label: string;
  people: ChoosablePerson[];
  chosen: ReadonlySet<number>;
  onChange: (chosen: Set<number>) => void;
}

/** A checkbox for each person: who something is approved for. */
export function PeopleChoice({ label, people, chosen, onChange }: PeopleChoiceProps) {
  return (
    <FormGroup row role="group" aria-label={label}>
      {people.map((person) => (
        <FormControlLabel
          key={person.id}
          label={person.display_name}
          control={
            <Checkbox
              checked={chosen.has(person.id)}
              onChange={(e) => {
                const next = new Set(chosen);
                if (e.target.checked) next.add(person.id);
                else next.delete(person.id);
                onChange(next);
              }}
            />
          }
        />
      ))}
    </FormGroup>
  );
}
