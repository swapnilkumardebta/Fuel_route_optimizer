from rest_framework import serializers


class RouteOptimizeRequestSerializer(serializers.Serializer):
    """Validates input locations for route optimization."""

    start = serializers.CharField(max_length=255, trim_whitespace=True)
    destination = serializers.CharField(max_length=255, trim_whitespace=True)

    def validate(self, attrs):
        if attrs['start'].lower() == attrs['destination'].lower():
            raise serializers.ValidationError(
                'Start and destination locations must be different.'
            )
        return attrs

