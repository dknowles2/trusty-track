import React from 'react';
import { getDeterministicColor, getInitials } from '../../../utils/avatarUtils';
import { getContrastColor } from '../../../utils/colors';

export interface ProjectorPhotoPairProps {
    racerImageUrl?: string | null;
    carImageUrl?: string | null;
    /**
     * Already-formatted name (`formatDisplayName` or server-resolved `lane.racerName`)
     * so alt text, hover title, and initials never leak a hidden surname.
     */
    displayName: string;
    /** Whether the racer's portrait may be shown (`shouldShowRacerPhoto(nameDisplay)`). */
    showRacerPhoto: boolean;
    /** Lowercase vehicle noun from `useTerminology()` (e.g. "car"). */
    vehicleLabel: string;
    /** Dimension used when a single photo (or initials fallback) is shown. */
    singleSize: string;
    /** Max dimension of each photo when both portrait and vehicle photos are shown. */
    pairSize: string;
    /** Rounded-square radius for the vehicle photo, distinguishing it from the circular portrait. */
    vehicleRadius?: string;
    /** Gap between the two photos when both are shown. */
    gap?: string;
    border?: string;
    boxShadow?: string;
    /**
     * Allow photos and initials circles to shrink below `pairSize` / `singleSize`
     * inside narrow flex cards (e.g. 6–8 lanes at 800×600) while keeping a 1:1
     * aspect ratio.
     */
    fluid?: boolean;
    /**
     * Stack the portrait and vehicle photos vertically instead of side by side
     * inside tall, narrow cards (e.g. 5–8 lanes or portrait tablet layouts).
     */
    stack?: boolean;
    style?: React.CSSProperties;
}

function initialsFromDisplayName(displayName: string): string {
    const parts = displayName.trim().split(/\s+/).filter(Boolean);
    if (parts.length === 0) return '';
    if (parts.length === 1) return getInitials(parts[0], '');
    return getInitials(parts[0], parts[parts.length - 1]);
}

/**
 * Renders both the racer's portrait and their vehicle photo in Projector Mode
 * (#1457), letting spectators associate each racer's face with their vehicle.
 *
 * - Both photos available (and portrait allowed by `nameDisplay`): shows both
 *   side by side (or stacked vertically when `stack` is set) — circular
 *   portrait and rounded-square vehicle photo, matching `LaneAvatar`'s visual
 *   distinction between a face and a vehicle.
 * - Only the vehicle photo available (or portrait hidden by `nameDisplay`):
 *   shows the vehicle photo alone at `singleSize` — `nameDisplay` privacy hides
 *   a child's face, never a vehicle.
 * - Only the portrait available: shows the circular portrait at `singleSize`.
 * - Neither photo available: shows a privacy-safe initials circle derived only
 *   from `displayName` so hidden surnames never leak into `title` or initials.
 */
const ProjectorPhotoPair: React.FC<ProjectorPhotoPairProps> = ({
    racerImageUrl,
    carImageUrl,
    displayName,
    showRacerPhoto,
    vehicleLabel,
    singleSize,
    pairSize,
    vehicleRadius = '1.2vmin',
    gap = '1vmin',
    border,
    boxShadow,
    fluid = false,
    stack = false,
    style,
}) => {
    const trimmedDisplayName = displayName.trim();
    const visibleRacerPhoto = showRacerPhoto ? (racerImageUrl || null) : null;
    const vehiclePhoto = carImageUrl || null;
    const vehicleAlt = trimmedDisplayName ? `${trimmedDisplayName}'s ${vehicleLabel}` : vehicleLabel;
    const decorationStyle: React.CSSProperties = {
        ...(border ? { border } : {}),
        ...(boxShadow ? { boxShadow } : {}),
    };

    if (visibleRacerPhoto && vehiclePhoto) {
        const photoStyle: React.CSSProperties = fluid
            ? stack
                ? {
                      width: pairSize,
                      maxWidth: '100%',
                      aspectRatio: '1 / 1',
                      minWidth: 0,
                      objectFit: 'cover',
                      boxSizing: 'border-box',
                      ...decorationStyle,
                  }
                : {
                      flex: `0 1 ${pairSize}`,
                      width: pairSize,
                      maxWidth: pairSize,
                      aspectRatio: '1 / 1',
                      minWidth: 0,
                      objectFit: 'cover',
                      boxSizing: 'border-box',
                      ...decorationStyle,
                  }
            : {
                  width: pairSize,
                  height: pairSize,
                  objectFit: 'cover',
                  boxSizing: 'border-box',
                  flexShrink: 0,
                  ...decorationStyle,
              };

        return (
            <div
                className="projector-photo-pair"
                data-testid="projector-photo-pair"
                data-stacked={stack ? 'true' : 'false'}
                style={{
                    display: 'flex',
                    flexDirection: stack ? 'column' : 'row',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap,
                    ...(fluid ? { width: '100%', minWidth: 0 } : { flexShrink: 0 }),
                    ...style,
                }}
            >
                <img
                    src={visibleRacerPhoto}
                    alt={trimmedDisplayName}
                    className="projector-racer-photo"
                    style={{ ...photoStyle, borderRadius: '50%' }}
                />
                <img
                    src={vehiclePhoto}
                    alt={vehicleAlt}
                    className="projector-vehicle-photo"
                    style={{ ...photoStyle, borderRadius: vehicleRadius }}
                />
            </div>
        );
    }

    const singleSizeStyle: React.CSSProperties = {
        width: singleSize,
        ...(fluid ? { maxWidth: '100%', aspectRatio: '1 / 1' } : { height: singleSize }),
        boxSizing: 'border-box',
        flexShrink: 0,
        ...decorationStyle,
    };

    if (vehiclePhoto) {
        return (
            <img
                src={vehiclePhoto}
                alt={vehicleAlt}
                className="projector-vehicle-photo"
                style={{
                    ...singleSizeStyle,
                    borderRadius: vehicleRadius,
                    objectFit: 'cover',
                    ...style,
                }}
            />
        );
    }

    if (visibleRacerPhoto) {
        return (
            <img
                src={visibleRacerPhoto}
                alt={trimmedDisplayName}
                className="projector-racer-photo"
                style={{
                    ...singleSizeStyle,
                    borderRadius: '50%',
                    objectFit: 'cover',
                    ...style,
                }}
            />
        );
    }

    const backgroundColor = getDeterministicColor(trimmedDisplayName);
    const color = getContrastColor(backgroundColor);
    const initials = initialsFromDisplayName(trimmedDisplayName);

    return (
        <div
            className="projector-initials-avatar"
            title={trimmedDisplayName || undefined}
            style={{
                ...singleSizeStyle,
                borderRadius: '50%',
                backgroundColor,
                color,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                ...(fluid ? { containerType: 'inline-size' as const } : {}),
                fontWeight: 'bold',
                lineHeight: 1,
                overflow: 'hidden',
                userSelect: 'none',
                ...style,
            }}
        >
            <span
                style={{
                    fontSize: fluid ? `min(40cqi, calc(${singleSize} * 0.4))` : `calc(${singleSize} * 0.4)`,
                    lineHeight: 1,
                }}
            >
                {initials}
            </span>
        </div>
    );
};

export default ProjectorPhotoPair;
