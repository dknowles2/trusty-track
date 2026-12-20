// @vitest-environment jsdom
import '../../../setupTests';
import { describe, it, expect, afterEach } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import ProjectorPhotoPair from './ProjectorPhotoPair';

afterEach(cleanup);

describe('ProjectorPhotoPair (#1457)', () => {
    it('renders both racer portrait and vehicle photo side by side when both exist', () => {
        render(
            <ProjectorPhotoPair
                racerImageUrl="/static/speedy.jpg"
                carImageUrl="/static/speedy-car.jpg"
                displayName="Speedy McQueen"
                showRacerPhoto={true}
                vehicleLabel="car"
                singleSize="14.5vmin"
                pairSize="12vmin"
                fluid
            />,
        );

        const pair = screen.getByTestId('projector-photo-pair');
        expect(pair).toBeInTheDocument();
        expect(pair.style.flexDirection).toBe('row');
        expect(pair.getAttribute('data-stacked')).toBe('false');

        const portrait = screen.getByAltText('Speedy McQueen') as HTMLImageElement;
        const vehicle = screen.getByAltText("Speedy McQueen's car") as HTMLImageElement;

        expect(portrait.getAttribute('src')).toBe('/static/speedy.jpg');
        expect(portrait.style.borderRadius).toBe('50%');
        expect(portrait.style.boxSizing).toBe('border-box');
        expect(portrait.style.aspectRatio).toBe('1 / 1');
        expect(vehicle.getAttribute('src')).toBe('/static/speedy-car.jpg');
        expect(vehicle.style.borderRadius).not.toBe('50%');
        expect(vehicle.style.boxSizing).toBe('border-box');
        expect(vehicle.style.aspectRatio).toBe('1 / 1');
    });

    it('stacks both photos vertically when stack is true', () => {
        render(
            <ProjectorPhotoPair
                racerImageUrl="/static/speedy.jpg"
                carImageUrl="/static/speedy-car.jpg"
                displayName="Speedy McQueen"
                showRacerPhoto={true}
                vehicleLabel="car"
                singleSize="14.5vmin"
                pairSize="8vmin"
                fluid
                stack
            />,
        );

        const pair = screen.getByTestId('projector-photo-pair');
        expect(pair.style.flexDirection).toBe('column');
        expect(pair.getAttribute('data-stacked')).toBe('true');

        const portrait = screen.getByAltText('Speedy McQueen') as HTMLImageElement;
        const vehicle = screen.getByAltText("Speedy McQueen's car") as HTMLImageElement;
        expect(portrait.style.maxWidth).toBe('100%');
        expect(portrait.style.aspectRatio).toBe('1 / 1');
        expect(vehicle.style.maxWidth).toBe('100%');
        expect(vehicle.style.aspectRatio).toBe('1 / 1');
    });

    it('hides the racer portrait when showRacerPhoto is false, while still showing the vehicle photo', () => {
        render(
            <ProjectorPhotoPair
                racerImageUrl="/static/speedy.jpg"
                carImageUrl="/static/speedy-car.jpg"
                displayName="Speedy M."
                showRacerPhoto={false}
                vehicleLabel="car"
                singleSize="14.5vmin"
                pairSize="12vmin"
            />,
        );

        expect(screen.queryByTestId('projector-photo-pair')).not.toBeInTheDocument();
        expect(screen.queryByAltText('Speedy M.')).not.toBeInTheDocument();
        expect(screen.queryByAltText('Speedy McQueen')).not.toBeInTheDocument();
        const vehicle = screen.getByAltText("Speedy M.'s car") as HTMLImageElement;
        expect(vehicle.getAttribute('src')).toBe('/static/speedy-car.jpg');
    });

    it('shows only the vehicle photo when no racer portrait is uploaded and respects fluid', () => {
        render(
            <ProjectorPhotoPair
                racerImageUrl={null}
                carImageUrl="/static/speedy-car.jpg"
                displayName="Speedy McQueen"
                showRacerPhoto={true}
                vehicleLabel="rocket"
                singleSize="14.5vmin"
                pairSize="12vmin"
                fluid
            />,
        );

        expect(screen.queryByTestId('projector-photo-pair')).not.toBeInTheDocument();
        const vehicle = screen.getByAltText("Speedy McQueen's rocket") as HTMLImageElement;
        expect(vehicle.getAttribute('src')).toBe('/static/speedy-car.jpg');
        expect(vehicle.style.maxWidth).toBe('100%');
        expect(vehicle.style.aspectRatio).toBe('1 / 1');
        expect(vehicle.style.boxSizing).toBe('border-box');
    });

    it('shows only the racer portrait directly when no vehicle photo is uploaded, with trimmed alt and fluid sizing', () => {
        render(
            <ProjectorPhotoPair
                racerImageUrl="/static/speedy.jpg"
                carImageUrl={null}
                displayName="Speedy McQueen "
                showRacerPhoto={true}
                vehicleLabel="car"
                singleSize="14.5vmin"
                pairSize="12vmin"
                fluid
            />,
        );

        expect(screen.queryByTestId('projector-photo-pair')).not.toBeInTheDocument();
        const portrait = screen.getByAltText('Speedy McQueen') as HTMLImageElement;
        expect(portrait.getAttribute('src')).toBe('/static/speedy.jpg');
        expect(portrait.getAttribute('alt')).toBe('Speedy McQueen');
        expect(portrait.style.borderRadius).toBe('50%');
        expect(portrait.style.maxWidth).toBe('100%');
        expect(portrait.style.aspectRatio).toBe('1 / 1');
        expect(portrait.style.boxSizing).toBe('border-box');
    });

    it('falls back to initials derived from displayName when neither photo is available and respects fluid', () => {
        render(
            <ProjectorPhotoPair
                racerImageUrl={null}
                carImageUrl={null}
                displayName="Speedy McQueen"
                showRacerPhoto={true}
                vehicleLabel="car"
                singleSize="14.5vmin"
                pairSize="12vmin"
                fluid
            />,
        );

        expect(screen.queryByRole('img')).not.toBeInTheDocument();
        const initialsText = screen.getByText('SM');
        const avatar = initialsText.closest('.projector-initials-avatar') as HTMLElement;
        expect(initialsText.tagName).toBe('SPAN');
        expect(avatar.getAttribute('title')).toBe('Speedy McQueen');
        expect(avatar.style.maxWidth).toBe('100%');
        expect(avatar.style.aspectRatio).toBe('1 / 1');
        expect(avatar.style.boxSizing).toBe('border-box');
        expect(avatar.style.containerType).toBe('inline-size');
        expect(initialsText.style.fontSize).toContain('40cqi');
    });

    it('never leaks a hidden surname in initials or title when showRacerPhoto is false and no car photo exists', () => {
        const { container } = render(
            <ProjectorPhotoPair
                racerImageUrl="/static/speedy.jpg"
                carImageUrl={null}
                displayName="Speedy"
                showRacerPhoto={false}
                vehicleLabel="car"
                singleSize="14.5vmin"
                pairSize="12vmin"
            />,
        );

        expect(screen.queryByRole('img')).not.toBeInTheDocument();
        const initials = screen.getByText('S');
        const avatar = initials.closest('.projector-initials-avatar') as HTMLElement;
        expect(avatar.getAttribute('title')).toBe('Speedy');
        expect(container.innerHTML).not.toContain('McQueen');
    });

    it('falls back to bare vehicleLabel for alt text when displayName is empty or whitespace', () => {
        render(
            <ProjectorPhotoPair
                racerImageUrl={null}
                carImageUrl="/static/speedy-car.jpg"
                displayName="   "
                showRacerPhoto={true}
                vehicleLabel="rocket"
                singleSize="14.5vmin"
                pairSize="12vmin"
            />,
        );

        const vehicle = screen.getByAltText('rocket') as HTMLImageElement;
        expect(vehicle.getAttribute('src')).toBe('/static/speedy-car.jpg');
    });
});
